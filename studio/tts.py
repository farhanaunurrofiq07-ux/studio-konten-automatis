"""Narasi TTS gratis dengan failover: edge-tts -> Windows SAPI -> senyap."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from . import config
from .utils import LOG, StudioError, ffmpeg, media_duration, run

_WORD_RE = re.compile(r"\S+")


class TTSResult:
    def __init__(self, path: Path, duration: float, provider: str) -> None:
        self.path = path
        self.duration = duration
        self.provider = provider


def estimate_seconds(text: str) -> float:
    words = len(_WORD_RE.findall(text))
    return max(1.2, words / 2.6 + 0.4)


def synthesize(text: str, out_path: Path) -> TTSResult:
    """Coba provider sesuai urutan di .env, pindah provider bila gagal."""
    text = text.strip()
    if not text:
        raise StudioError("Teks narasi kosong.")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for provider in config.tts_provider_order():
        if provider == "sapi" and not config.is_windows():
            LOG.info("TTS sapi dilewati: hanya tersedia di Windows")
            continue
        try:
            if provider == "edge":
                path = _edge(text, out_path)
            elif provider == "sapi":
                path = _sapi(text, out_path)
            elif provider == "silent":
                path = _silent(text, out_path)
            else:
                continue
            duration = media_duration(path)
            LOG.info("Narasi %s via %s (%.1fs): %s", out_path.name, provider, duration, text[:50])
            return TTSResult(path, duration, provider)
        except Exception as exc:
            errors.append(f"{provider}: {exc}")
            LOG.warning("TTS %s gagal: %s", provider, exc)
    if not errors:
        raise StudioError(
            "Tidak ada provider TTS yang bisa dipakai di sistem ini. "
            "Isi TTS_PROVIDERS dengan edge atau silent."
        )
    raise StudioError("Semua provider TTS gagal. " + " | ".join(errors))


def _edge(text: str, out_path: Path) -> Path:
    try:
        import edge_tts
    except ImportError as exc:
        raise StudioError("edge-tts belum terpasang (pip install edge-tts)") from exc
    target = out_path.with_suffix(".mp3")
    communicate = edge_tts.Communicate(text, config.tts_voice(), rate=config.tts_rate())

    async def _save() -> None:
        await communicate.save(str(target))

    asyncio.run(_save())
    if not target.exists() or target.stat().st_size < 500:
        raise StudioError("edge-tts menghasilkan file kosong")
    return target


def _sapi(text: str, out_path: Path) -> Path:
    """Suara Windows bawaan, tanpa internet. Keluaran WAV."""
    target = out_path.with_suffix(".wav")
    txt = out_path.with_suffix(".txt")
    txt.write_text(text, encoding="utf-8")
    script = out_path.with_suffix(".ps1")
    script.write_text(
        "param($TextFile,$OutFile)\n"
        "Add-Type -AssemblyName System.Speech\n"
        "$t = Get-Content -Raw -Encoding UTF8 $TextFile\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "try { $s.SelectVoice('Microsoft Gadis') } catch { }\n"
        "$s.Rate = 0\n"
        "$s.SetOutputToWaveFile($OutFile)\n"
        "$s.Speak($t)\n"
        "$s.Dispose()\n",
        encoding="utf-8",
    )
    powershell = config.env("POWERSHELL_EXE", "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
    run(
        [
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            str(txt),
            str(target),
        ],
        timeout=180,
    )
    if not target.exists():
        raise StudioError("SAPI tidak menghasilkan file")
    return target


def _silent(text: str, out_path: Path) -> Path:
    """Cadangan terakhir: audio senyap. Hanya dipakai bila .env meminta silent."""
    if config.env("ALLOW_SILENT_TTS", "") != "1":
        raise StudioError("Provider senyap dilarang. Isi ALLOW_SILENT_TTS=1 bila mau.")
    target = out_path.with_suffix(".m4a")
    seconds = estimate_seconds(text)
    ffmpeg(
        [
            "-f", "lavfi",
            "-i", f"anullsrc=r=48000:cl=stereo:d={seconds:.2f}",
            "-c:a", "aac",
            "-b:a", "96k",
            "-y",
            str(target),
        ],
        timeout=120,
    )
    return target
