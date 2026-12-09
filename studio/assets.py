"""Modul aset klip video.

Aturan Farhan: video memakai footage yang bergerak. Modul ini hanya menerima
file video, dan menolak gambar diam. Mode mock membuat klip uji bergerak
dengan ffmpeg (warna + gerak + teks waktu) supaya alur bisa diuji tanpa GPU.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import config
from .storage import Job
from .utils import LOG, StudioError, ffmpeg, media_duration

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".avif", ".tif", ".tiff"}


def list_clips() -> list[Path]:
    folder = config.paths().clips
    clips = [p for p in sorted(folder.iterdir()) if p.suffix.lower() in VIDEO_EXT]
    return clips


def check_not_image(path: Path) -> None:
    if path.suffix.lower() in IMAGE_EXT:
        raise StudioError(
            f"Ditolak: {path.name} adalah gambar diam. Video harus klip yang bergerak."
        )


def resolve_clip(name: str) -> Path:
    """Cari klip di clips/inbox, lalu di folder job."""
    candidate = Path(name)
    if candidate.is_absolute() and candidate.exists():
        check_not_image(candidate)
        return candidate
    for base in (config.paths().clips, config.paths().jobs / "clips"):
        path = base / name
        if path.exists():
            check_not_image(path)
            return path
    raise StudioError(f"Klip tidak ditemukan: {name}. Taruh di folder clips/inbox.")


def mock_clips(count: int = 6, seconds: float = 5.0, force: bool = False) -> list[Path]:
    """Buat klip uji bergerak 704x1280 (seperti keluaran Kaggle Wan 2.2)."""
    folder = config.paths().clips
    folder.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    fps = 24
    for index in range(1, count + 1):
        target = folder / f"mock_{index:02d}.mp4"
        if target.exists() and not force:
            made.append(target)
            continue
        hue = (index * 37) % 360
        label = f"KLIP UJI {index:02d}"
        vf = (
            f"hue=h={hue},"
            "drawbox=x='mod(t*90\\,704)':y=980:w=180:h=180:color=white@0.55:t=fill,"
            f"drawtext=fontfile='{_font()}':text='{label}':x=48:y=64:fontsize=54:"
            "fontcolor=white:box=1:boxcolor=black@0.45:boxborderw=16,"
            f"drawtext=fontfile='{_font()}':text='%{{pts\\:hms}}':x=48:y=160:fontsize=44:"
            "fontcolor=#ffe066:box=1:boxcolor=black@0.35:boxborderw=12"
        )
        ffmpeg(
            [
                "-f", "lavfi",
                "-i", f"testsrc2=size=704x1280:rate={fps}:duration={seconds}",
                "-vf", vf,
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "24",
                "-pix_fmt", "yuv420p",
                "-y",
                str(target),
            ],
            timeout=300,
        )
        LOG.info("Klip uji dibuat: %s", target.name)
        made.append(target)
    return made


def _font() -> str:
    path = config.font_path()
    return path.replace("\\", "/").replace(":", "\\:") if path else ""


def assign_shots(job: Job, lines: list[str], clips: list[Path] | None = None) -> list[dict[str, Any]]:
    """Pasang tiap baris narasi ke satu klip, urut, dengan durasi 5 detik."""
    clips = clips or list_clips()
    if not clips:
        raise StudioError(
            "Tidak ada klip video di clips/inbox. Jalankan: python -m studio mock-clips"
        )
    base_seconds = config.shot_seconds()
    shots: list[dict[str, Any]] = []
    cursor = 0.0
    for index, line in enumerate(lines):
        clip = clips[index % len(clips)]
        try:
            clip_len = media_duration(clip)
        except StudioError:
            clip_len = base_seconds
        duration = max(base_seconds, round(clip_len, 2))
        shots.append(
            {
                "order": index + 1,
                "clip": clip.name,
                "start": round(cursor, 3),
                "duration": duration,
                "line": line,
            }
        )
        cursor += duration
    return shots
