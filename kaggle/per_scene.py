"""Buat klip per scene: satu scene = satu kernel Kaggle sendiri.

Alur lama menjejalkan banyak scene ke satu kernel. Kernel mati di tengah,
lalu semua klip ikut hilang. Di sini setiap scene punya kernel sendiri
dengan slug ``<job>-s1`` .. ``<job>-s6``, sehingga yang gagal hanya 1 scene.

Dipakai GitHub Actions (produksi.yml). Jalan lokal juga bisa:

  py -3 -m kaggle.per_scene --job 2026-12-11-7bb64d --username farhanrofiq \
      --batas-detik 720 --percobaan 2 --paralel 6

Resume: klip yang sudah ada >10 KB dilewati. Bukti Telegram dikirim
sebegitu scene pertama yang baru jadi masuk — tanpa menunggu scene lain.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio import pipeline  # noqa: E402
from studio.notifier import Telegram  # noqa: E402
from studio.storage import load_job  # noqa: E402
from studio.utils import ffmpeg_exe  # noqa: E402

GLOBAL_STYLE = (
    "photorealistic, natural light, well lit, evenly exposed, "
    "vertical 9:16, cinematic, 35mm film grain"
)
MAKS_PARALEL = 6
COBA_PER_SCENE = 2
BATAS_SCENE_DETIK = 720  # 12 menit per scene
UKURAN_MIN_KLIP = 10_000


def slug_job(job_id: str, index: int, username: str) -> str:
    return f"{username}/wan22-{job_id}-s{index}"


def slug_bersih(job_id: str) -> str:
    return re.sub(r"[^a-z0-9-]", "-", job_id.lower()).strip("-")


def run_cmd(args: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, cwd=str(ROOT)
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, "timeout menjalankan perintah"
    except OSError as exc:
        return -1, str(exc)


def status_kernel(slug: str) -> str:
    kode, out = run_cmd([sys.executable, "-m", "kaggle", "kernels", "status", slug])
    if kode != 0:
        return f"gagal cek status: {out.strip()[:200]}"
    m = re.search(r"KernelWorkerStatus\.(\w+)", out)
    return m.group(1) if m else out.strip()[:120]


def log_terakhir(slug: str, baris: int = 8) -> str:
    kode, out = run_cmd(
        [sys.executable, "-m", "kaggle", "kernels", "logs", slug], timeout=180
    )
    if kode != 0 or not out.strip():
        return "(log kernel kosong/tidak tersedia)"
    ekor = [l for l in out.splitlines() if l.strip()]
    return "\n".join(ekor[-baris:])[:900] or "(log kernel kosong)"


def buat_folder_kernel(job_id: str, index: int, scene: dict, mode: str) -> Path:
    """Folder push untuk 1 scene: notebook terpatch + metadata slug sendiri.

    id scene ditulis eksplisit (001..006) supaya nama klip hasil kernel
    selalu sama dengan nomor scene aslinya.
    """
    scene = {"id": f"{index:03d}", **scene}
    folder = ROOT / "kaggle" / "push" / f"{job_id}-s{index}"
    folder.mkdir(parents=True, exist_ok=True)
    data_scene = ROOT / "kaggle" / "push" / f"scene-{index}.json"
    data_scene.write_text(
        json.dumps([scene], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    kode, out = run_cmd(
        [
            sys.executable,
            "kaggle/patch_notebook.py",
            "--scenes",
            str(data_scene),
            "--out",
            str(folder),
            "--mode",
            mode,
        ],
        timeout=120,
    )
    if kode != 0:
        raise RuntimeError(f"patch_notebook gagal: {out.strip()[:300]}")
    meta = json.loads(
        (ROOT / "kaggle/push/kernel-metadata.json").read_text(encoding="utf-8")
    )
    # Judul harus menghasilkan slug sama dengan id, kalau tidak Kaggle menolak.
    meta["id"] = slug_job(slug_bersih(job_id), index, USERNAME)
    meta["title"] = f"Wan22 {slug_bersih(job_id)} s{index}"
    (folder / "kernel-metadata.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )
    return folder


def push_kernel(slug: str, folder: Path) -> tuple[bool, str]:
    kode, out = run_cmd(
        [sys.executable, "-m", "kaggle", "kernels", "push", "-p", str(folder)],
        timeout=300,
    )
    if kode == 0:
        return True, out.strip()
    return False, out.strip()[:500]


def tunggu_kernel(slug: str, batas_detik: int) -> tuple[str, str]:
    """Tunggu maks batas_detik. Kembali (status, pesan).

    Sesudah push, Kaggle kadang balas 404 beberapa detik karena sesi kernel
    belum tercatat. Itu BUKAN error kernel: anggap QUEUED dan terus tunggu.
    """
    mulai = time.time()
    terakhir = "QUEUED"
    while True:
        st = status_kernel(slug)
        low = st.lower()
        if low.startswith("gagal cek status"):
            if re.search(r"404|not found|permission|denied", low):
                terakhir = "QUEUED (sesi belum tercatat di Kaggle)"
            else:
                terakhir = st
        else:
            terakhir = st
            if low == "complete":
                return "COMPLETE", "kernel selesai"
            if any(k in low for k in ("error", "cancel", "dead")):
                return "ERROR", f"status kernel {terakhir}\n{log_terakhir(slug)}"
            if "fail" in low and "gagal cek" not in low:
                return "ERROR", f"status kernel {terakhir}\n{log_terakhir(slug)}"
            if "quota" in low or "maximum" in low or "exceeded" in low:
                return "QUOTA", st
        if time.time() - mulai > batas_detik:
            return "TIMEOUT", (
                f"belum selesai dalam {batas_detik // 60} menit "
                f"(status terakhir {terakhir})"
            )
        time.sleep(20)


def ambil_klip(slug: str, tujuan: Path, nama_tujuan: str) -> bool:
    tujuan.mkdir(parents=True, exist_ok=True)
    tmp = ROOT / "kaggle" / "push" / f"out-{slug.split('/', 1)[-1]}"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    kode, _ = run_cmd(
        [sys.executable, "-m", "kaggle", "kernels", "output", slug, "-p", str(tmp)],
        timeout=300,
    )
    if kode != 0:
        return False
    cari = list(tmp.rglob("*.mp4"))
    for mp4 in cari:
        if mp4.stat().st_size > UKURAN_MIN_KLIP:
            shutil.copy2(mp4, tujuan / nama_tujuan)
            return True
    return False


def skala_1080(clip: Path, out: Path) -> Path:
    """Naikkan ke 1080x1920 pakai lanczos + pad. File tetap ringan (CRF 23)."""
    vf = (
        "scale=1080:1920:flags=lanczos:force_original_aspect_ratio=increase,"
        "crop=1080:1920,setsar=1,format=yuv420p"
    )
    proc = subprocess.run(
        [
            ffmpeg_exe(), "-y", "-i", str(clip), "-vf", vf, "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", str(out),
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg skala gagal: {(proc.stderr or '')[-300:]}")
    return out


def kirim_bukti(tg: Telegram, clip: Path, job_id: str, index: int, naskah: str) -> str | None:
    """Kirim klip 1080x1920 ke Telegram. Kembali None bila sukses, else pesan error."""
    try:
        skala = clip.parent / f"bukti-{clip.stem}.mp4"
        skala_1080(clip, skala)
        tg.send_video(
            skala,
            caption=(
                f"BUKTI: scene {index} job {job_id} sudah jadi "
                f"({skala.stat().st_size // 1024} KB, 1080x1920).\n"
                f"Naskah: {naskah[:120]}"
            ),
        )
        return None
    except Exception as exc:  # Telegram/ffmpeg mati tidak menggagalkan scene
        return str(exc)[:300]


def kabar(tg: Telegram | None, teks: str) -> None:
    if tg is None:
        print(teks, flush=True)
        return
    try:
        tg.send_message(teks)
    except Exception as exc:
        print(f"kabar gagal ({exc}): {teks}", flush=True)


def kerjakan_scene(
    job_id: str,
    index: int,
    scene: dict,
    mode: str,
    folder_klip: Path,
    tg: Telegram | None,
    batas_detik: int,
    percobaan_maks: int,
    bukti_lock,
    kunci_push=None,
) -> dict:
    """Satu scene = satu kernel. Hasil: dict status scene itu."""
    sid = f"{index:03d}"
    hasil_klip = folder_klip / f"{sid}.mp4"
    if hasil_klip.exists() and hasil_klip.stat().st_size > UKURAN_MIN_KLIP:
        return {"index": index, "status": "skip", "pesan": "klip sudah ada (resume)",
                "file": hasil_klip.name, "ukuran": hasil_klip.stat().st_size}

    prompt = scene.get("prompt", "").strip()
    if GLOBAL_STYLE not in prompt:
        scene = {**scene, "prompt": (prompt + ", " + GLOBAL_STYLE).strip(", ")}

    slug = slug_job(slug_bersih(job_id), index, USERNAME)
    pesan_error = ""
    for coba in range(1, percobaan_maks + 1):
        try:
            folder = buat_folder_kernel(job_id, index, scene, mode)
        except Exception as exc:
            pesan_error = f"siapkan kernel gagal: {exc}"
            continue

        # Push satu-satu (jarak 8 dtk) supaya tidak kena 429. Sesudah push,
        # kernel jalan sendiri di Kaggle jadi scene lain tidak menunggu.
        if kunci_push is not None:
            ok, out = push_serial(slug, folder, kunci_push)
        else:
            ok, out = push_kernel(slug, folder)
        if not ok:
            pesan_error = f"push kernel gagal: {out}"
            if re.search(r"quota|maximum|exceeded", out, re.I):
                kabar(tg, f"Scene {index} job {job_id}: kuota GPU Kaggle habis. "
                          f"Push ditolak: {out[:200]}")
                return {"index": index, "status": "gagal", "pesan": pesan_error,
                        "file": "", "ukuran": 0}
            if re.search(r"429|too many requests|rate.?limit", out, re.I):
                # Batas Kaggle: tunggu lalu coba lagi (tetap 1 percobaan penuh).
                time.sleep(60)
                if kunci_push is not None:
                    ok2, out2 = push_serial(slug, folder, kunci_push)
                else:
                    ok2, out2 = push_kernel(slug, folder)
                if ok2:
                    pesan_error = out2
                else:
                    pesan_error = f"push kernel gagal setelah tunggu: {out2}"
                    continue
            else:
                continue

        state, pesan = tunggu_kernel(slug, batas_detik)
        if state == "QUOTA":
            kabar(tg, f"Scene {index} job {job_id}: kuota GPU Kaggle habis "
                      f"({pesan[:200]}). Scene lain tetap jalan.")
            return {"index": index, "status": "gagal",
                    "pesan": f"kuota GPU habis: {pesan}", "file": "", "ukuran": 0}

        if state == "COMPLETE" and ambil_klip(slug, folder_klip, hasil_klip.name):
            ukuran = hasil_klip.stat().st_size if hasil_klip.exists() else 0
            if ukuran > UKURAN_MIN_KLIP:
                # Bukti pertama: kirim begitu scene pertama yang baru jadi masuk.
                with bukti_lock:
                    if not bukti_lock.terkirim:
                        bukti_lock.terkirim = True
                        err = kirim_bukti(tg, hasil_klip, job_id, index,
                                          scene.get("narasi", ""))
                        if err:
                            kabar(tg, f"Scene {index} jadi tapi bukti gagal "
                                      f"terkirim: {err}")
                return {"index": index, "status": "jadi",
                        "pesan": f"percobaan {coba}", "file": hasil_klip.name,
                        "ukuran": ukuran}
            pesan_error = "kernel selesai tapi klip kosong/kecil"
        else:
            pesan_error = pesan or state
        print(f"scene {index} percobaan {coba} gagal: {pesan_error[:300]}", flush=True)
    return {"index": index, "status": "gagal", "pesan": pesan_error[:900],
            "file": "", "ukuran": 0}


class _KunciPush:
    """Push kernel harus satu-satu: Kaggle membatasi 429 bila 6 push bersamaan."""

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self._terakhir = 0.0

    def __enter__(self):
        self._lock.acquire()
        jarak = time.time() - self._terakhir
        if jarak < 8:
            time.sleep(8 - jarak)
        return self

    def __exit__(self, *a):
        self._terakhir = time.time()
        self._lock.release()


def push_serial(slug: str, folder: Path, kunci_push) -> tuple[bool, str]:
    with kunci_push:
        return push_kernel(slug, folder)


class _KunciBukti:
    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self.terkirim = False

    def __enter__(self):
        self._lock.acquire()
        return self

    def __exit__(self, *a):
        self._lock.release()


USERNAME = "farhanrofiq"


def main() -> int:
    global USERNAME
    ap = argparse.ArgumentParser(description="Buat klip per scene di Kaggle.")
    ap.add_argument("--job", required=True)
    ap.add_argument("--username", default=os.environ.get("KAGGLE_USERNAME", "farhanrofiq"))
    ap.add_argument("--mode", default="cepat")
    ap.add_argument("--batas-detik", type=int, default=BATAS_SCENE_DETIK)
    ap.add_argument("--percobaan", type=int, default=COBA_PER_SCENE)
    ap.add_argument("--paralel", type=int, default=MAKS_PARALEL)
    ap.add_argument("--ruang", default="",
                    help="folder klip tujuan (default clips/<job>)")
    args = ap.parse_args()

    USERNAME = args.username or "farhanrofiq"
    job = load_job(args.job)
    scenes = pipeline.scenes_for_job(job, 0)
    folder_klip = Path(args.ruang) if args.ruang else ROOT / "clips" / args.job
    folder_klip.mkdir(parents=True, exist_ok=True)
    mode = args.mode if args.mode in ("cepat", "kualitas") else "cepat"

    try:
        tg: Telegram | None = Telegram()
    except Exception:
        tg = None

    kabar(tg, f"Produksi per-scene mulai: job {args.job}, {len(scenes)} scene, "
              f"paralel maks {min(args.paralel, MAKS_PARALEL)}, mode {mode}.")

    kunci = _KunciBukti()
    kunci_push = _KunciPush()
    hasil: dict[int, dict] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(args.paralel, MAKS_PARALEL))) as ex:
        masa_depan = {
            ex.submit(
                kerjakan_scene, args.job, i, scene, mode, folder_klip, tg,
                args.batas_detik, args.percobaan, kunci, kunci_push,
            ): i
            for i, scene in enumerate(scenes, start=1)
        }
        for fut in as_completed(masa_depan):
            i = masa_depan[fut]
            try:
                hasil[i] = fut.result()
            except Exception as exc:
                hasil[i] = {"index": i, "status": "gagal",
                            "pesan": f"pengecualian: {exc}", "file": "", "ukuran": 0}
            print(f"scene {i}: {hasil[i]['status']} {hasil[i].get('pesan', '')[:120]}",
                  flush=True)

    jadi = [h for h in hasil.values() if h["status"] in ("jadi", "skip")]
    gagal = [h for h in hasil.values() if h["status"] == "gagal"]
    for h in gagal:
        kabar(
            tg,
            f"Scene {h['index']} job {args.job} GAGAL.\nSebab: {h['pesan'][:800]}",
        )
    kabar(
        tg,
        f"Produksi per-scene selesai: job {args.job}. "
        f"Jadi: {len(jadi)} scene ({', '.join(str(h['index']) for h in sorted(jadi, key=lambda x: x['index'])) or '-'}). "
        f"Gagal: {len(gagal)} scene ({', '.join(str(h['index']) for h in gagal) or '-'}).",
    )
    print(json.dumps({"hasil": hasil}, ensure_ascii=False, indent=2))
    return 0 if jadi else 2


if __name__ == "__main__":
    raise SystemExit(main())
