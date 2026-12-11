"""Renderer ffmpeg: klip -> narasi -> musik -> subtitle terbakar -> export.

Klip dari Kaggle sudah bergerak. Renderer tidak pernah memakai gambar diam.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import config, subtitles
from .assets import resolve_clip
from .storage import Job, record_render
from .tts import synthesize
from .utils import LOG, StudioError, ffmpeg, human_mb, media_duration

FORMATS: dict[str, tuple[int, int]] = {"9:16": (1080, 1920), "16:9": (1920, 1080)}
MUSIC_EXT = {".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac"}


def _filter_path(path: Path) -> str:
    text = str(path.resolve()).replace("\\", "/")
    return text.replace(":", "\\:")


def ensure_music() -> Path | None:
    """Ambil musik latar dari assets/music. Bila kosong, buat bed lokal."""
    folder = config.paths().music
    folder.mkdir(parents=True, exist_ok=True)
    files = [p for p in sorted(folder.iterdir()) if p.suffix.lower() in MUSIC_EXT]
    if files:
        return files[0]
    bed = folder / "bed-lokal.m4a"
    if bed.exists():
        return bed
    LOG.info("Tidak ada musik di assets/music. Membuat bed lokal (uji).")
    ffmpeg(
        [
            "-f", "lavfi",
            "-i", "sine=frequency=220:sample_rate=48000:duration=30",
            "-f", "lavfi",
            "-i", "sine=frequency=277:sample_rate=48000:duration=30",
            "-f", "lavfi",
            "-i", "sine=frequency=330:sample_rate=48000:duration=30",
            "-filter_complex",
            "[0:a][1:a][2:a]amix=inputs=3:normalize=0,volume=0.25,tremolo=f=0.15:d=0.4[a]",
            "-map", "[a]",
            "-c:a", "aac",
            "-b:a", "128k",
            "-y",
            str(bed),
        ],
        timeout=180,
    )
    return bed


def narrate(job: Job, shots: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Buat narasi per shot (di-cache di folder job)."""
    job.ensure_dirs()
    existing = {int(k): v for k, v in (job.data.get("narration") or {}).items()}
    result: dict[int, dict[str, Any]] = {}
    for shot in shots:
        order = int(shot["order"])
        text = (shot.get("line") or "").strip()
        cached = existing.get(order)
        if cached and Path(cached["path"]).exists() and cached.get("text") == text:
            result[order] = cached
            continue
        if not text:
            continue
        out = job.audio_dir / f"narasi_{order:02d}"
        tts = synthesize(text, out)
        result[order] = {
            "path": str(tts.path),
            "duration": round(tts.duration, 3),
            "provider": tts.provider,
            "text": text,
        }
    job.data["narration"] = {str(k): v for k, v in result.items()}
    job.save()
    return result


def _normalize_clip(clip: Path, out: Path, seconds: float, width: int, height: int) -> Path:
    vf = (
        f"scale={width}:{height}:flags=lanczos:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:flags=lanczos,fps={config.fps()},setsar=1,format=yuv420p"
    )
    ffmpeg(
        [
            "-stream_loop", "-1",
            "-i", str(clip),
            "-t", f"{seconds:.3f}",
            "-vf", vf,
            "-an",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-y",
            str(out),
        ],
        timeout=900,
    )
    return out


def _concat(parts: list[Path], out: Path) -> Path:
    listing = out.with_suffix(".txt")
    listing.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in parts) + "\n", encoding="utf-8"
    )
    ffmpeg(
        ["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-y", str(out)],
        timeout=600,
    )
    return out


def _mix_audio(
    narrations: list[tuple[int, Path]],
    music: Path | None,
    total_seconds: float,
    out: Path,
) -> Path:
    args: list[str] = []
    for _, path in narrations:
        args += ["-i", str(path)]
    music_index = None
    if music is not None:
        music_index = len(narrations)
        args += ["-stream_loop", "-1", "-i", str(music)]

    filters: list[str] = []
    labels: list[str] = []
    for index, (delay_ms, _) in enumerate(narrations):
        filters.append(f"[{index}:a]adelay={delay_ms}|{delay_ms},volume=1.0[a{index}]")
        labels.append(f"[a{index}]")
    if music_index is not None:
        fade_out = max(0.0, total_seconds - 2.0)
        filters.append(
            f"[{music_index}:a]atrim=0:{total_seconds:.3f},asetpts=PTS-STARTPTS,"
            f"volume={config.music_volume()},afade=t=in:st=0:d=1.2,"
            f"afade=t=out:st={fade_out:.3f}:d=2.0[am]"
        )
        labels.append("[am]")
    filters.append(
        "".join(labels)
        + f"amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,"
        + "alimiter=limit=0.95,aresample=48000[aout]"
    )

    ffmpeg(
        args
        + [
            "-filter_complex", ";".join(filters),
            "-map", "[aout]",
            "-t", f"{total_seconds:.3f}",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "48000",
            "-ac", "2",
            "-y",
            str(out),
        ],
        timeout=600,
    )
    return out


def render(job: Job, fmt: str, force: bool = False) -> Path:
    """Render satu format. Hasil: output/<job>/<job>_<fmt>.mp4"""
    if fmt not in FORMATS:
        raise StudioError(f"Format tidak dikenal: {fmt}. Pilih 9:16 atau 16:9.")
    width, height = FORMATS[fmt]
    portrait = height > width

    shots = job.read_shots()
    job.ensure_dirs()
    target = config.paths().outputs / job.id / f"{job.id}_{fmt.replace(':', 'x')}.mp4"
    if target.exists() and not force and target.stat().st_size > 100_000:
        LOG.info("Hasil sudah ada, pakai ulang: %s", target)
        return target

    narrations = narrate(job, shots)
    total = sum(float(shot["duration"]) for shot in shots)

    # 1. Normalisasi tiap klip ke ukuran target
    parts: list[Path] = []
    for shot in shots:
        clip = resolve_clip(shot["clip"])
        norm = job.work_dir / f"{fmt.replace(':', 'x')}_norm_{int(shot['order']):02d}.mp4"
        LOG.info("Normalisasi klip %s (%.1fs)", clip.name, float(shot["duration"]))
        try:
            _normalize_clip(clip, norm, float(shot["duration"]), width, height)
        except StudioError as exc:
            raise StudioError(f"Klip {clip.name} gagal diproses: {exc}") from exc
        parts.append(norm)

    # 2. Gabung berurutan
    video = _concat(parts, job.work_dir / f"{fmt.replace(':', 'x')}_video.mp4")

    # 3. Audio: narasi sesuai waktu shot + musik latar
    tracks: list[tuple[int, Path]] = []
    for shot in shots:
        info = narrations.get(int(shot["order"]))
        if info:
            tracks.append((int(float(shot["start"]) * 1000), Path(info["path"])))
    audio = _mix_audio(tracks, ensure_music(), total, job.work_dir / f"{fmt.replace(':', 'x')}_audio.m4a")

    # 4. Subtitle terbakar dari narasi
    durations = {int(k): float(v["duration"]) for k, v in narrations.items()}
    cues = subtitles.cues_from_shots(shots, durations)
    ass = subtitles.build_ass(
        job.work_dir / f"subs_{fmt.replace(':', 'x')}.ass", cues, width, height, portrait
    )

    # 5. Export
    target.parent.mkdir(parents=True, exist_ok=True)
    LOG.info("Export %s -> %s", fmt, target)
    ffmpeg(
        [
            "-i", str(video),
            "-i", str(audio),
            "-vf", f"subtitles=filename='{_filter_path(ass)}'",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "21",
            "-pix_fmt", "yuv420p",
            "-r", str(config.fps()),
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            "-y",
            str(target),
        ],
        timeout=1800,
    )
    if not target.exists() or target.stat().st_size < 50_000:
        raise StudioError(f"Hasil render kosong: {target}")

    record_render()
    job.data.setdefault("outputs", {})[fmt] = str(target)
    job.save()
    LOG.info("Selesai %s (%s, %.1fs)", target.name, human_mb(target), media_duration(target))
    return target


def render_all(job: Job, formats: list[str] | None = None, force: bool = False) -> dict[str, Path]:
    results: dict[str, Path] = {}
    for fmt in formats or config.output_formats():
        results[fmt] = render(job, fmt, force=force)
    return results
