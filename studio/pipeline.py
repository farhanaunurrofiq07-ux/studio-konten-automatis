"""Pipeline: topik -> skrip -> shot list -> narasi -> render -> preview."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import assets, config, notifier, renderer, textgen
from .storage import Job, new_job, next_topic
from .utils import LOG, StudioError, media_duration, today


MOCK_BLOCKED = (
    "Tidak ada klip asli di clips/inbox. Pipeline berhenti supaya tidak membuat klip palsu. "
    "Ambil klip Wan 2.2 dari Kaggle: kaggle kernels output farhanrofiq/wan22-klip -p out/kaggle "
    "lalu python -m studio attach-job --job <id> --folder out/kaggle. "
    "Untuk uji tanpa GPU, set MOCK=1 lebih dulu."
)


def build_shots(job: Job, lines: list[str]) -> list[dict[str, Any]]:
    clips = assets.list_clips()
    if not clips:
        if not config.mock_enabled():
            raise StudioError(MOCK_BLOCKED)
        LOG.warning("MOCK=1: memakai klip uji palsu, bukan klip asli.")
        clips = assets.mock_clips()
    shots = assets.assign_shots(job, lines, clips)
    job.write_shots(shots)
    job.set_status("shotlisted", f"{len(shots)} shot")
    return shots


def create_from_topic(topic: str, job_id: str | None = None) -> Job:
    job = new_job(topic, job_id=job_id)
    LOG.info("Job baru: %s (%s)", job.id, topic)
    script = textgen.generate_script(topic)
    job.data["script"] = script
    job.data["scenes"] = scenes_dari_script(script)
    job.data.setdefault("mode", "cepat")
    job.save()
    job.set_status("scripted", f"provider teks: {script.get('provider')}")
    if assets.list_clips() or config.mock_enabled():
        build_shots(job, script["lines"])
    else:
        LOG.warning(
            "Klip asli belum ada. Shot list job %s dibuat setelah klip turun dari Kaggle.",
            job.id,
        )
    return job


def scenes_dari_script(script: dict[str, Any]) -> list[dict[str, str]]:
    """Scene (narasi + prompt visual) dari skrip, dengan cadangan dari lines."""
    scenes = []
    for item in script.get("scenes") or []:
        if not isinstance(item, dict):
            continue
        narasi = str(item.get("narasi") or "").strip()
        prompt = str(item.get("prompt") or "").strip()
        if narasi:
            scenes.append({"narasi": narasi, "prompt": prompt})
    if scenes:
        return scenes
    return [{"narasi": str(line), "prompt": ""} for line in script.get("lines") or []]


def scenes_for_job(job: Job, limit: int = 0) -> list[dict[str, str]]:
    """Scene milik job. Job lama tanpa scenes memakai baris naskahnya."""
    scenes = job.data.get("scenes") or scenes_dari_script(job.data.get("script") or {})
    if limit and limit > 0:
        scenes = scenes[:limit]
    return scenes


def attach_clips(job: Job, folder: Path, limit: int = 0) -> list[dict[str, Any]]:
    """Pasangkan klip hasil Kaggle ke scene berurutan. Satu scene = satu klip."""
    folder = Path(folder)
    files = sorted(
        (p for p in folder.rglob("*.mp4") if p.stat().st_size > 10_000),
        key=lambda p: p.name,
    )
    scenes = scenes_for_job(job, limit)
    if not scenes:
        raise StudioError(f"Job {job.id} tidak punya scene. Isi job.json dulu.")
    if not files:
        raise StudioError(f"Tidak ada .mp4 di {folder}.")
    if len(files) < len(scenes):
        LOG.warning(
            "Klip kurang: butuh %s, ada %s. Render memakai klip yang ada dulu.",
            len(scenes), len(files),
        )
        scenes = scenes[:len(files)]
    inbox = config.paths().clips
    inbox.mkdir(parents=True, exist_ok=True)
    shots: list[dict[str, Any]] = []
    cursor = 0.0
    for index, scene in enumerate(scenes):
        clip = files[index]
        try:
            durasi = max(config.shot_seconds(), round(media_duration(clip), 2))
        except StudioError:
            durasi = config.shot_seconds()
        shots.append(
            {
                "order": index + 1,
                "clip": clip.name,
                "start": round(cursor, 3),
                "duration": durasi,
                "line": scene["narasi"],
            }
        )
        cursor += durasi
        if not (inbox / clip.name).exists():
            shutil.copy2(clip, inbox / clip.name)
    job.write_shots(shots)
    job.set_status("shotlisted", f"{len(shots)} scene, klip dari Kaggle")
    return shots


def render_job(job: Job, formats: list[str] | None = None, force: bool = False) -> dict[str, Path]:
    formats = formats or config.output_formats()
    LOG.info("Render job %s format %s", job.id, ", ".join(formats))
    results = renderer.render_all(job, formats, force=force)
    job.data["outputs"] = {fmt: str(path) for fmt, path in results.items()}
    job.save()
    job.set_status("rendered", f"{len(results)} video")
    return results


def prepare_and_render(topic: str, formats: list[str] | None = None) -> Job:
    job = create_from_topic(topic)
    render_job(job, formats)
    return job


def daily_cycle(send_preview: bool = True) -> Job:
    """Satu siklus harian. Dipanggil Task Scheduler."""
    LOG.info("===== Siklus harian mulai (%s) =====", today())
    topic = next_topic()
    job = prepare_and_render(topic)
    if send_preview and config.telegram_enabled():
        try:
            notifier.send_preview(job)
        except Exception as exc:
            LOG.error("Preview gagal dikirim: %s", exc)
            notifier.notify_failure("kirim preview", str(exc), job.id)
    else:
        LOG.info("Telegram belum diisi. Preview tidak dikirim. Job: %s", job.id)
    LOG.info("===== Siklus harian selesai: %s =====", job.id)
    return job


def demo(topic: str = "Demo alur mock Studio Konten", clip_count: int = 6, force: bool = False) -> Job:
    """Alur penuh tanpa GPU: klip mock -> skrip -> narasi TTS -> 9:16 + 16:9."""
    if not config.mock_enabled():
        raise StudioError("Perintah demo memakai klip palsu. Set MOCK=1 lebih dulu.")
    LOG.warning("MOCK=1: klip demo palsu, jangan dipakai untuk konten sungguhan.")
    assets.mock_clips(count=clip_count, force=force)
    job = new_job(f"{topic} {today()}")
    script = {
        "title": topic,
        "hook": "Ini video uji dari Studio Konten Otomatis.",
        "lines": [
            "Ini video uji dari Studio Konten Otomatis.",
            "Semua klip dibuat di laptop dengan ffmpeg, tanpa GPU.",
            "Narasi memakai suara gratis edge-tts.",
            "Subtitle dibakar langsung ke video.",
            "Musik latar ikut dicampur ke audio.",
            "Video siap ditinjau lewat bot Telegram.",
        ],
        "description": "Video uji alur mock. Bukan untuk diunggah.",
        "hashtags": ["#uji", "#mock"],
        "provider": "mock-demo",
    }
    job.data["script"] = script
    job.set_status("scripted", "demo mock")
    build_shots(job, script["lines"])
    render_job(job, config.output_formats(), force=force)
    return job
