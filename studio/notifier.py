"""Notifier Telegram (tanpa dependensi luar, hanya pustaka standar).

Fitur: kirim preview video, tombol Setuju/Tunda/Tolak, laporan status,
laporan sisa kuota, dan peringatan bila ada langkah gagal.
Token dibaca dari .env: TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from . import config, textgen
from .storage import Job, load_job, load_quotas, list_jobs
from .utils import LOG, StudioError

API = "https://api.telegram.org/bot{token}/{method}"
OFFSET_PATH: Path | None = None


def _offset_path() -> Path:
    global OFFSET_PATH
    if OFFSET_PATH is None:
        OFFSET_PATH = config.paths().data / "telegram_offset.json"
    return OFFSET_PATH


class TelegramError(StudioError):
    pass


class Telegram:
    def __init__(self, token: str | None = None, chat_id: str | None = None) -> None:
        self.token = token or config.telegram_token()
        self.chat_id = str(chat_id or config.telegram_chat_id())
        if not self.token:
            raise TelegramError("TELEGRAM_BOT_TOKEN belum diisi di .env")

    # --- transport --------------------------------------------------
    def _url(self, method: str) -> str:
        return API.format(token=self.token, method=method)

    def _send(self, method: str, body: bytes, content_type: str, timeout: int = 120) -> dict[str, Any]:
        last_error = ""
        for attempt in range(3):
            request = urllib.request.Request(self._url(method), data=body, method="POST")
            request.add_header("Content-Type", content_type)
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    payload = json.loads(response.read().decode("utf-8", "replace"))
                if not payload.get("ok", False):
                    raise TelegramError(f"Telegram menolak {method}: {payload.get('description')}")
                return payload.get("result", {})
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                raise TelegramError(f"HTTP {exc.code} dari Telegram: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = str(getattr(exc, "reason", exc))
                LOG.warning("Telegram %s gagal (coba %s/3): %s", method, attempt + 1, last_error)
                time.sleep(2 + attempt * 3)
        raise TelegramError(f"Telegram tidak bisa dihubungi: {last_error}")

    def call(self, method: str, payload: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        return self._send(method, body, "application/json", timeout=timeout)

    def upload(self, method: str, fields: dict[str, str], file_field: str, path: Path, timeout: int = 300) -> dict[str, Any]:
        boundary = "----studio" + uuid.uuid4().hex
        chunks: list[bytes] = []
        for key, value in fields.items():
            chunks.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode("utf-8")
            )
        chunks.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
                f"filename=\"{path.name}\"\r\nContent-Type: video/mp4\r\n\r\n"
            ).encode("utf-8")
        )
        body = b"".join(chunks) + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode("utf-8")
        return self._send(method, body, f"multipart/form-data; boundary={boundary}", timeout=timeout)

    # --- pesan ------------------------------------------------------
    def send_message(self, text: str, keyboard: list[list[dict[str, str]]] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text[:4000],
            "disable_web_page_preview": True,
        }
        if keyboard:
            payload["reply_markup"] = {"inline_keyboard": keyboard}
        return self.call("sendMessage", payload)

    def send_video(self, path: Path, caption: str = "", keyboard: list[list[dict[str, str]]] | None = None) -> dict[str, Any]:
        fields = {
            "chat_id": self.chat_id,
            "caption": caption[:1000],
            "supports_streaming": "true",
        }
        if keyboard:
            fields["reply_markup"] = json.dumps({"inline_keyboard": keyboard})
        return self.upload("sendVideo", fields, "video", path)

    def send_document(self, path: Path, caption: str = "") -> dict[str, Any]:
        return self.upload(
            "sendDocument", {"chat_id": self.chat_id, "caption": caption[:1000]}, "document", path
        )

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        try:
            self.call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:190]})
        except TelegramError as exc:
            LOG.warning("answerCallbackQuery gagal: %s", exc)

    def edit_caption(self, chat_id: str, message_id: int, caption: str) -> None:
        try:
            self.call(
                "editMessageCaption",
                {"chat_id": chat_id, "message_id": message_id, "caption": caption[:1000]},
            )
        except TelegramError as exc:
            LOG.warning("editMessageCaption gagal: %s", exc)


# --- payload --------------------------------------------------------------
def approval_keyboard(job_id: str) -> list[list[dict[str, str]]]:
    return [
        [
            {"text": "Setuju", "callback_data": f"setuju:{job_id}"},
            {"text": "Tunda", "callback_data": f"tunda:{job_id}"},
            {"text": "Tolak", "callback_data": f"tolak:{job_id}"},
        ],
        [{"text": "Buat klip", "callback_data": f"buat-klip:{job_id}"}],
    ]


def rating_keyboard(job_id: str) -> list[list[dict[str, str]]]:
    """Tombol nilai sesudah video terkirim. Disimpan worker ke memori proyek."""
    return [
        [
            {"text": "Bagus", "callback_data": f"nilai:bagus:{job_id}"},
            {"text": "Kurang", "callback_data": f"nilai:kurang:{job_id}"},
        ]
    ]


def render_preview_caption(job: Job) -> str:
    script = job.script
    outputs = job.outputs
    lines = [
        f"Preview siap ditinjau: {job.id}",
        f"Judul: {script.get('title', job.topic)}",
        f"Topik: {job.topic}",
        f"Durasi/format: {', '.join(outputs.keys()) or '-'}",
        "",
        "Narasi:",
    ]
    for index, line in enumerate(script.get("lines", [])[:6], start=1):
        lines.append(f"{index}. {line}")
    if script.get("hashtags"):
        lines.append("")
        lines.append("Tagar: " + " ".join(script["hashtags"]))
    lines.append("")
    lines.append("Pilih: Setuju / Tunda / Tolak")
    return "\n".join(lines)


def send_preview(job: Job, tg: Telegram | None = None) -> None:
    """Kirim video preview + tombol persetujuan."""
    tg = tg or Telegram()
    outputs = job.outputs
    if not outputs:
        raise StudioError(f"Job {job.id} belum punya hasil render.")
    caption = render_preview_caption(job)
    keyboard = approval_keyboard(job.id)
    order = ["9:16", "16:9"]
    first = next((outputs[f] for f in order if outputs.get(f)), None)
    if not first:
        first = next(iter(outputs.values()))
    for fmt in order:
        path = outputs.get(fmt)
        if not path or not Path(path).exists():
            continue
        try:
            tg.send_video(
                Path(path),
                f"{caption}\nFormat: {fmt}",
                keyboard=keyboard if fmt == "9:16" or first == path else None,
            )
        except TelegramError as exc:
            LOG.warning("Kirim video %s gagal: %s. Coba kirim sebagai dokumen.", fmt, exc)
            tg.send_document(Path(path), f"{caption}\nFormat: {fmt}")
    if job.status != "awaiting_approval":
        job.set_status("awaiting_approval", "preview dikirim ke Telegram")
    LOG.info("Preview job %s terkirim ke Telegram", job.id)


def status_text() -> str:
    quotas = load_quotas()
    jobs = list_jobs(limit=8)
    lines = ["Status Studio Konten Otomatis", f"Tanggal: {quotas.get('date')}", ""]
    if jobs:
        lines.append("Job terakhir:")
        for job in jobs:
            decision = (job.approval or {}).get("decision") or "-"
            lines.append(f"- {job.id} | {job.status} | {decision}")
    else:
        lines.append("Belum ada job.")
    lines.append("")
    lines.append("Sisa kuota hari ini:")
    lines.extend(textgen.quota_lines())
    provider_used = quotas.get("providers", {})
    if provider_used:
        lines.append("")
        lines.append("Pemakaian: " + ", ".join(f"{k}={v.get('used', 0)}" for k, v in provider_used.items()))
    lines.append("")
    lines.append(f"Video dirender hari ini: {quotas.get('render', {}).get('videos', 0)}")
    return "\n".join(lines)


def notify_failure(step: str, error: str, job_id: str = "-") -> None:
    """Lapor kegagalan ke Telegram. Tidak melempar error bila Telegram mati."""
    if not config.telegram_enabled():
        LOG.warning("Telegram belum diisi. Kegagalan %s tidak dikirim: %s", step, error)
        return
    try:
        tg = Telegram()
        tg.send_message(
            "Langkah gagal\n"
            f"Job: {job_id}\n"
            f"Langkah: {step}\n"
            f"Pesan: {error[:600]}\n\n"
            "Cek log: logs/studio.log"
        )
    except Exception as exc:
        LOG.error("Gagal mengirim laporan kegagalan: %s", exc)


# --- terima perintah ------------------------------------------------------
def _apply_decision(job_id: str, decision: str, by: str) -> str:
    try:
        job = load_job(job_id)
    except StudioError as exc:
        return f"Job tidak ditemukan: {job_id}"
    mapping = {
        "setuju": ("approved", "disetujui"),
        "tunda": ("postponed", "ditunda"),
        "tolak": ("rejected", "ditolak"),
    }
    status, label = mapping[decision]
    job.set_approval(decision=status, by=by)
    job.set_status(status, f"{label} lewat Telegram oleh {by}")
    if status == "approved":
        note = "Disetujui. Video siap diunggah manual ke Shorts dan YouTube."
    elif status == "postponed":
        note = "Ditunda. Bot akan mengirim preview lagi pada jadwal berikutnya."
    else:
        note = "Ditolak. Job dihentikan. Ubah topik di content_plan.csv."
    return note


def handle_callback(tg: Telegram, callback: dict[str, Any]) -> None:
    data = (callback.get("data") or "").strip()
    callback_id = callback.get("id", "")
    user = (callback.get("from") or {}).get("username") or (callback.get("from") or {}).get("first_name") or "Farhan"
    if ":" not in data:
        tg.answer_callback(callback_id, "Tombol tidak dikenal")
        return
    decision, job_id = data.split(":", 1)
    if decision not in ("setuju", "tunda", "tolak"):
        tg.answer_callback(callback_id, "Tombol tidak dikenal")
        return
    note = _apply_decision(job_id, decision, user)
    tg.answer_callback(callback_id, note[:190])
    message = callback.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id") or tg.chat_id)
    try:
        tg.send_message(f"{job_id}\n{note}")
    except TelegramError as exc:
        LOG.warning("Balasan keputusan gagal: %s", exc)
    LOG.info("Keputusan %s untuk job %s oleh %s", decision, job_id, user)


def _command_reply(tg: Telegram, text: str) -> None:
    parts = text.strip().split()
    if not parts:
        return
    command = parts[0].split("@")[0].lower()
    args = parts[1:]
    if command in ("/start", "/bantu", "/help"):
        tg.send_message(
            "Studio Konten Otomatis\n\n"
            "Perintah:\n"
            "/status - status job dan kuota\n"
            "/kuota - sisa kuota provider hari ini\n"
            "/daftar - 8 job terakhir\n"
            "/preview <id> - kirim preview + tombol\n"
            "/setuju <id> - setujui job\n"
            "/tunda <id> - tunda job\n"
            "/tolak <id> - tolak job\n"
        )
    elif command == "/status":
        tg.send_message(status_text())
    elif command == "/kuota":
        tg.send_message("Sisa kuota hari ini:\n" + "\n".join(textgen.quota_lines()))
    elif command == "/daftar":
        jobs = list_jobs(limit=8)
        if not jobs:
            tg.send_message("Belum ada job.")
            return
        tg.send_message(
            "\n".join(f"{j.id} | {j.status} | {j.topic[:40]}" for j in jobs)
        )
    elif command == "/preview" and args:
        try:
            send_preview(load_job(args[0]), tg)
        except StudioError as exc:
            tg.send_message(f"Gagal: {exc}")
    elif command in ("/setuju", "/tunda", "/tolak") and args:
        tg.send_message(_apply_decision(args[0], command[1:], "Farhan (perintah teks)"))
    else:
        tg.send_message("Perintah tidak dikenal. Kirim /bantu.")


def _load_offset() -> int:
    try:
        data = json.loads(_offset_path().read_text(encoding="utf-8"))
        return int(data.get("offset", 0))
    except Exception:
        return 0


def _save_offset(offset: int) -> None:
    path = _offset_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"offset": offset}), encoding="utf-8")


def poll_once(tg: Telegram, offset: int, timeout: int = 25) -> int:
    updates = tg.call(
        "getUpdates",
        {"offset": offset, "timeout": timeout, "allowed_updates": ["message", "callback_query"]},
        timeout=timeout + 20,
    )
    if isinstance(updates, list):
        for update in updates:
            offset = max(offset, int(update.get("update_id", 0)) + 1)
            try:
                if "callback_query" in update:
                    handle_callback(tg, update["callback_query"])
                elif "message" in update:
                    message = update["message"]
                    chat_id = str((message.get("chat") or {}).get("id") or "")
                    if chat_id and tg.chat_id and chat_id != tg.chat_id:
                        LOG.warning("Abaikan pesan dari chat lain: %s", chat_id)
                        continue
                    text = message.get("text") or message.get("caption") or ""
                    if text.startswith("/"):
                        _command_reply(tg, text)
            except Exception as exc:
                LOG.exception("Update gagal diproses: %s", exc)
            _save_offset(offset)
    return offset


def run_bot() -> None:
    tg = Telegram()
    if not tg.chat_id:
        raise TelegramError("TELEGRAM_CHAT_ID belum diisi di .env")
    offset = _load_offset()
    LOG.info("Bot Telegram aktif. Chat tujuan: %s", tg.chat_id)
    try:
        tg.send_message("Bot Studio Konten aktif. Kirim /bantu untuk daftar perintah.")
    except TelegramError as exc:
        LOG.warning("Sapaan awal gagal: %s", exc)
    backoff = 3
    while True:
        try:
            offset = poll_once(tg, offset)
            backoff = 3
        except TelegramError as exc:
            LOG.error("Polling gagal: %s", exc)
            time.sleep(backoff)
            backoff = min(60, backoff * 2)
        except KeyboardInterrupt:
            LOG.info("Bot dihentikan.")
            return
