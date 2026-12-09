"""Alat bantu: log, ffmpeg, subprocess, waktu, slug."""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config

LOG = logging.getLogger("studio")
_READY = False

WIB = timezone(timedelta(hours=7))


class StudioError(RuntimeError):
    """Kesalahan yang bisa ditangani pipeline."""


def setup_logging(verbose: bool = False) -> logging.Logger:
    global _READY
    if _READY:
        return LOG
    LOG.setLevel(logging.DEBUG)
    LOG.propagate = False
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(fmt)
    LOG.addHandler(console)

    log_dir = config.paths().logs
    file_handler = RotatingFileHandler(
        log_dir / "studio.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)
    LOG.addHandler(file_handler)
    _READY = True
    return LOG


def now_wib() -> datetime:
    return datetime.now(WIB)


def now_iso() -> str:
    return now_wib().isoformat(timespec="seconds")


def today() -> str:
    return now_wib().strftime("%Y-%m-%d")


# --- ffmpeg ---------------------------------------------------------------
def ffmpeg_exe() -> str:
    """Cari ffmpeg: env STUDIO_FFMPEG -> tools/ffmpeg -> PATH -> imageio-ffmpeg."""
    custom = config.env("STUDIO_FFMPEG")
    if custom and Path(custom).exists():
        return custom
    local = config.paths().tools / "ffmpeg" / "bin" / "ffmpeg.exe"
    if local.exists():
        return str(local)
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - hanya bila paket hilang
        raise StudioError(
            "ffmpeg tidak ditemukan. Pasang ffmpeg, atau jalankan: pip install imageio-ffmpeg"
        ) from exc


def run(cmd: list[str], timeout: int = 1800, check: bool = True) -> subprocess.CompletedProcess:
    """Jalankan perintah tanpa shell, tangkap keluaran."""
    LOG.debug("$ %s", " ".join(str(c) for c in cmd))
    proc = subprocess.run(
        [str(c) for c in cmd],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        encoding="utf-8",
    )
    if check and proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-12:]
        raise StudioError(
            "Perintah gagal (%s): %s\n%s" % (proc.returncode, Path(str(cmd[0])).name, "\n".join(tail))
        )
    return proc


def ffmpeg(args: list[str], timeout: int = 1800) -> subprocess.CompletedProcess:
    return run([ffmpeg_exe(), "-hide_banner", "-nostdin", "-loglevel", "error", *args], timeout=timeout)


_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def media_duration(path: Path) -> float:
    """Durasi media dalam detik, dibaca dari keluaran ffmpeg -i."""
    proc = run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], check=False)
    match = _DUR_RE.search(proc.stderr or "")
    if not match:
        raise StudioError(f"Durasi tidak terbaca: {path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def has_audio_stream(path: Path) -> bool:
    proc = run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], check=False)
    text = proc.stderr or ""
    return "Audio:" in text


def slugify(text: str, limit: int = 40) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (text[:limit] or "konten").strip("-")


def human_mb(path: Path) -> str:
    try:
        return "%.1f MB" % (path.stat().st_size / 1_048_576)
    except OSError:
        return "?"


def ensure_utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(name))
