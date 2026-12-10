"""Antarmuka baris perintah: python -m studio <perintah>."""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
from pathlib import Path

from . import __version__, assets, config, notifier, pipeline, renderer, scheduler, textgen
from .storage import list_jobs, load_job, next_topic, quota_snapshot
from .utils import (
    LOG,
    StudioError,
    ensure_utf8_stdout,
    ffmpeg_exe,
    human_mb,
    media_duration,
    setup_logging,
)


SEND_LIMIT = 49 * 1024 * 1024  # Telegram menolak video di atas 50 MB.


def cmd_plan(args: argparse.Namespace) -> int:
    """Ambil topik berikutnya, buat ide + skrip + shot list. Dipakai GitHub Actions."""
    topic = next_topic()
    job = pipeline.create_from_topic(topic)
    script = job.script
    provider = script.get("provider", "-")
    model = script.get("model", "-")
    print(f"Topik: {topic}")
    print(f"Job: {job.id}")
    print(f"Judul: {script.get('title')}")
    for index, line in enumerate(script.get("lines", []), start=1):
        print(f"  {index}. {line}")
    print(f"Teks: {provider} / {model}")
    print(f"Shot list: {job.shots_path}")
    print(f"JOB_ID={job.id}")
    if config.telegram_enabled() and not args.no_notify:
        summary = "\n".join(
            [
                "Rencana harian siap",
                f"Job: {job.id}",
                f"Topik: {topic}",
                f"Judul: {script.get('title')}",
                f"Teks: {provider} / {model}",
                "",
                *[f"{i}. {line}" for i, line in enumerate(script.get("lines", []), start=1)],
                "",
                f"Render: python -m studio render --job {job.id} --format 9:16",
            ]
        )
        try:
            hasil = notifier.Telegram().send_message(
                summary, keyboard=notifier.approval_keyboard(job.id)
            )
            baris_tombol = (hasil.get("reply_markup") or {}).get("inline_keyboard") or []
            print(
                "Ringkasan terkirim ke Telegram. "
                f"Tombol persetujuan: {len(baris_tombol)} baris, "
                f"{sum(len(b) for b in baris_tombol)} tombol."
            )
        except Exception as exc:
            print(f"Ringkasan gagal dikirim: {exc}")
    return 0


def cmd_deliver(args: argparse.Namespace) -> int:
    """Kirim hasil render ke Telegram. Video di atas 50 MB diganti tautan artifact."""
    job = load_job(args.job)
    if not config.telegram_enabled():
        print("Telegram belum diisi. Video tidak dikirim.")
        return 3
    if not job.outputs:
        print(f"Job {job.id} belum punya hasil render.")
        return 2
    tg = notifier.Telegram()
    artifact = args.artifact_url or os.environ.get("ARTIFACT_URL", "")
    failed = 0
    for fmt, path in job.outputs.items():
        file_path = Path(path)
        if not file_path.exists():
            print(f"{fmt}: file tidak ada ({file_path.name})")
            failed += 1
            continue
        size = file_path.stat().st_size
        caption = (
            f"Video {fmt} siap ditinjau\n"
            f"Job: {job.id}\n"
            f"Judul: {job.script.get('title', job.topic)}\n"
            f"Ukuran: {size / 1_048_576:.1f} MB"
        )
        if size <= SEND_LIMIT:
            try:
                tg.send_video(file_path, caption, keyboard=notifier.approval_keyboard(job.id))
                print(f"{fmt}: terkirim ({size / 1_048_576:.1f} MB)")
            except Exception as exc:
                print(f"{fmt}: gagal kirim video ({exc})")
                failed += 1
        else:
            link = artifact or "(tautan artifact tidak tersedia)"
            tg.send_message(f"{caption}\n\nVideo lebih dari 50 MB. Unduh di sini:\n{link}")
            print(f"{fmt}: terlalu besar ({size / 1_048_576:.1f} MB), kirim tautan artifact")
    if len(job.outputs) - failed > 0:
        try:
            tg.send_message(
                f"Video {job.id} sudah dikirim.\n"
                "Bagaimana hasilnya? Satu klik membantuku belajar gaya yang kamu suka.",
                keyboard=notifier.rating_keyboard(job.id),
            )
            print("Pertanyaan nilai terkirim.")
        except Exception as exc:
            print(f"Pertanyaan nilai gagal dikirim: {exc}")
    return 0 if failed == 0 else 2


def cmd_init(args: argparse.Namespace) -> int:
    paths = config.paths()
    for folder in (paths.clips, paths.music, paths.jobs, paths.data, paths.logs, paths.outputs):
        folder.mkdir(parents=True, exist_ok=True)
    env_file = paths.root / ".env"
    if not env_file.exists():
        example = paths.root / ".env.example"
        if example.exists():
            env_file.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
            print("File .env dibuat dari .env.example. Isi kuncinya sendiri.")
    print(f"Struktur siap di {paths.root}")
    if not assets.list_clips():
        print("Folder clips/inbox belum berisi klip asli. Ambil dari Kaggle (lihat kaggle/README).")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    print(f"Studio Konten Otomatis {__version__}")
    print(f"Python: {platform.python_version()} ({sys.executable})")
    ok = True
    try:
        exe = ffmpeg_exe()
        print(f"ffmpeg: {exe}")
        from .utils import run

        version = run([exe, "-version"], check=False).stdout.splitlines()
        print("  " + (version[0] if version else "versi tidak terbaca"))
    except Exception as exc:
        ok = False
        print(f"ffmpeg: GAGAL ({exc})")
    font = config.font_path()
    print(f"Font subtitle: {font or 'TIDAK DITEMUKAN (set STUDIO_FONT)'}")
    env_file = config.paths().root / ".env"
    print(f".env: {'ada' if env_file.exists() else 'BELUM ADA (salin dari .env.example)'}")
    print(f"Telegram: {'siap' if config.telegram_enabled() else 'belum diisi (bot nonaktif)'}")
    for name, key in (
        ("Gemini", config.gemini_key()),
        ("Groq", config.groq_key()),
        ("OpenRouter", config.openrouter_key()),
        ("Cloudflare", config.cloudflare_token()),
    ):
        print(f"Provider {name}: {'ada' if key else 'kosong'}")
    try:
        import edge_tts  # noqa: F401

        print("edge-tts: terpasang")
    except ImportError:
        ok = False
        print("edge-tts: BELUM terpasang (pip install -r requirements.txt)")
    clips = assets.list_clips()
    print(f"Klip di clips/inbox: {len(clips)}")
    print(f"Scheduler: {scheduler.status()}")
    print("Hasil: " + ("siap" if ok else "ada masalah, cek baris di atas"))
    return 0 if ok else 1


def cmd_mock_clips(args: argparse.Namespace) -> int:
    made = assets.mock_clips(count=args.count, force=args.force)
    for path in made:
        print(f"{path.name} ({media_duration(path):.1f}s, {human_mb(path)})")
    print(f"{len(made)} klip di {config.paths().clips}")
    return 0


def cmd_mode(args: argparse.Namespace) -> int:
    job = load_job(args.job)
    print(job.data.get("mode") or "cepat")
    return 0


def cmd_set_mode(args: argparse.Namespace) -> int:
    job = load_job(args.job)
    job.data["mode"] = args.mode
    job.save()
    print(f"Mode job {job.id}: {args.mode}")
    return 0


def cmd_scenes(args: argparse.Namespace) -> int:
    """Cetak scene job sebagai JSON untuk pembuat klip Kaggle."""
    job = load_job(args.job)
    scenes = pipeline.scenes_for_job(job, args.limit)
    if not scenes:
        print(f"Job {job.id} tidak punya scene.", file=sys.stderr)
        return 2
    tanpa_prompt = [s for s in scenes if not s.get("prompt")]
    if tanpa_prompt:
        print(
            f"Peringatan: {len(tanpa_prompt)} scene belum punya prompt visual.",
            file=sys.stderr,
        )
    print(json.dumps(scenes, ensure_ascii=False, indent=2))
    return 0


def cmd_attach_clips(args: argparse.Namespace) -> int:
    """Pasang klip hasil Kaggle ke scene job: satu scene = satu klip."""
    job = load_job(args.job)
    try:
        shots = pipeline.attach_clips(job, Path(args.folder), args.limit)
    except StudioError as exc:
        print(f"Gagal pasang klip: {exc}", file=sys.stderr)
        return 2
    print(f"{len(shots)} scene terpasang ke klip di {args.folder}")
    for shot in shots:
        print(f"{shot['order']}. {shot['clip']} ({shot['duration']}s): {shot['line'][:60]}")
    return 0


def cmd_new(args: argparse.Namespace) -> int:
    job = pipeline.create_from_topic(args.topic, job_id=args.id)
    print(f"Job dibuat: {job.id}")
    print(f"Judul: {job.script.get('title')}")
    for line in job.script.get("lines", []):
        print(f"  - {line}")
    print(f"Shot list: {job.shots_path}")
    print(f"Render: python -m studio render --job {job.id} --format 9:16")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    job = load_job(args.job)
    formats = config.output_formats() if args.format == "both" else [args.format]
    try:
        results = pipeline.render_job(job, formats, force=args.force)
    except StudioError as exc:
        LOG.error("Render gagal: %s", exc)
        notifier.notify_failure("render", str(exc), job.id)
        return 2
    for fmt, path in results.items():
        print(f"{fmt}: {path} ({media_duration(path):.1f}s, {human_mb(path)})")
    return 0


def cmd_notify(args: argparse.Namespace) -> int:
    if not config.telegram_enabled():
        print("Telegram belum diisi di .env (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).")
        return 3
    job = load_job(args.job)
    notifier.send_preview(job)
    print(f"Preview {job.id} terkirim.")
    return 0


def cmd_kabar(args: argparse.Namespace) -> int:
    """Kirim satu pesan progres singkat ke Telegram. Gagal kirim tidak fatal."""
    if not config.telegram_enabled():
        print("Telegram belum diisi. Kabar tidak dikirim.")
        return 0
    try:
        notifier.Telegram().send_message(args.teks)
        print(f"Kabar terkirim: {args.teks}")
    except Exception as exc:
        print(f"Kabar gagal dikirim: {exc}")
    return 0


def cmd_bot(args: argparse.Namespace) -> int:
    if not config.telegram_enabled():
        print("Telegram belum diisi di .env. Bot tidak bisa jalan.")
        return 3
    notifier.run_bot()
    return 0


def cmd_schedule(args: argparse.Namespace) -> int:
    try:
        job = pipeline.daily_cycle(send_preview=not args.no_notify)
    except Exception as exc:
        LOG.error("Siklus harian gagal: %s", exc)
        notifier.notify_failure("siklus harian", str(exc))
        return 2
    print(f"Siklus selesai: {job.id}")
    for fmt, path in job.outputs.items():
        print(f"{fmt}: {path}")
    return 0


def cmd_service(args: argparse.Namespace) -> int:
    action = args.action
    try:
        if action == "install":
            print("Scheduler: " + scheduler.install())
        elif action == "remove":
            print("Dihapus: " + scheduler.uninstall())
        else:
            print(scheduler.status())
    except StudioError as exc:
        print(f"Gagal: {exc}")
        return 2
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    print(notifier.status_text())
    print()
    print(scheduler.status())
    return 0


def cmd_kuota(args: argparse.Namespace) -> int:
    print("Sisa kuota hari ini:")
    print("\n".join(textgen.quota_lines()))
    print()
    print(f"Video dirender hari ini: {quota_snapshot()['render'].get('videos', 0)}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    jobs = list_jobs(limit=args.limit)
    if not jobs:
        print("Belum ada job.")
        return 0
    for job in jobs:
        decision = (job.approval or {}).get("decision") or "-"
        print(f"{job.id:32s} {job.status:18s} {decision:10s} {job.topic[:40]}")
    return 0


def cmd_attach_job(args: argparse.Namespace) -> int:
    """Pasang folder klip Kaggle ke job, lalu buat ulang shot list."""
    job = load_job(args.job)
    source = Path(args.folder).expanduser()
    if not source.exists():
        print(f"Folder tidak ada: {source}")
        return 2
    clips = sorted(
        p
        for p in source.iterdir()
        if p.suffix.lower() in assets.VIDEO_EXT and not assets.is_mock(p)
    )
    if not clips:
        print(f"Tidak ada klip video asli di {source}")
        return 2
    inbox = config.paths().clips
    inbox.mkdir(parents=True, exist_ok=True)
    dipakai: list[Path] = []
    for clip in clips:
        target = inbox / clip.name
        if not target.exists():
            shutil.copy2(clip, target)
        dipakai.append(target)
    shots = assets.assign_shots(job, job.script.get("lines", []), dipakai)
    job.write_shots(shots)
    print(f"{len(shots)} shot memakai klip dari {source}")
    for shot in shots:
        print(f"  {shot['order']}. {shot['clip']} ({shot['duration']}s) {shot['line'][:40]}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    job = pipeline.demo(clip_count=args.clips, force=args.force)
    print(f"Job demo: {job.id}")
    for fmt, path in job.outputs.items():
        file_path = Path(path)
        print(f"{fmt}: {file_path} ({media_duration(file_path):.1f}s, {human_mb(file_path)})")
    if config.telegram_enabled() and not args.no_notify:
        try:
            notifier.send_preview(job)
            print("Preview dikirim ke Telegram.")
        except Exception as exc:
            print(f"Preview gagal dikirim: {exc}")
    else:
        print("Telegram belum diisi. Preview tidak dikirim.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m studio",
        description="Studio Konten Otomatis - video 9:16 dan 16:9 dari klip GPU gratis.",
    )
    parser.add_argument("--verbose", action="store_true", help="log rinci")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="siapkan folder dan .env")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("doctor", help="cek ffmpeg, font, .env, provider")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("mock-clips", help="buat klip uji bergerak dengan ffmpeg")
    p.add_argument("--count", type=int, default=6)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_mock_clips)

    p = sub.add_parser("new", help="buat job baru dari topik")
    p.add_argument("--topic", required=True)
    p.add_argument("--id", default=None)
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("render", help="render video job")
    p.add_argument("--job", required=True)
    p.add_argument("--format", default="9:16", choices=["9:16", "16:9", "both"])
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("attach-job", help="pakai klip Kaggle untuk job")
    p.add_argument("--job", required=True)
    p.add_argument("--folder", required=True)
    p.set_defaults(func=cmd_attach_job)

    p = sub.add_parser("mode", help="cetak mode render job (cepat/kualitas)")
    p.add_argument("--job", required=True)
    p.set_defaults(func=cmd_mode)

    p = sub.add_parser("set-mode", help="atur mode render job")
    p.add_argument("--job", required=True)
    p.add_argument("--mode", required=True, choices=["cepat", "kualitas"])
    p.set_defaults(func=cmd_set_mode)

    p = sub.add_parser("scenes", help="cetak scene job (narasi + prompt visual) sebagai JSON")
    p.add_argument("--job", required=True)
    p.add_argument("--limit", type=int, default=0, help="batasi jumlah scene (uji hemat kuota)")
    p.set_defaults(func=cmd_scenes)

    p = sub.add_parser("attach-clips", help="pasang klip Kaggle ke scene job")
    p.add_argument("--job", required=True)
    p.add_argument("--folder", required=True)
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(func=cmd_attach_clips)

    p = sub.add_parser("plan", help="topik berikutnya -> ide + skrip + shot list (GitHub Actions)")
    p.add_argument("--no-notify", action="store_true")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("deliver", help="kirim hasil render ke Telegram (GitHub Actions)")
    p.add_argument("--job", required=True)
    p.add_argument("--artifact-url", default="")
    p.set_defaults(func=cmd_deliver)

    p = sub.add_parser("notify", help="kirim preview + tombol ke Telegram")
    p.add_argument("--job", required=True)
    p.set_defaults(func=cmd_notify)

    p = sub.add_parser("kabar", help="kirim satu pesan progres ke Telegram")
    p.add_argument("--teks", required=True)
    p.set_defaults(func=cmd_kabar)

    p = sub.add_parser("bot", help="jalankan bot Telegram (polling)")
    p.set_defaults(func=cmd_bot)

    p = sub.add_parser("schedule", help="jalankan siklus harian sekali (dipakai Task Scheduler)")
    p.add_argument("--no-notify", action="store_true")
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("service", help="pasang/hapus jadwal Windows")
    p.add_argument("action", nargs="?", default="status", choices=["install", "remove", "status"])
    p.set_defaults(func=cmd_service)

    p = sub.add_parser("status", help="laporan status + kuota")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("kuota", help="sisa kuota provider")
    p.set_defaults(func=cmd_kuota)

    p = sub.add_parser("list", help="daftar job")
    p.add_argument("--limit", type=int, default=15)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("demo", help="alur penuh mode mock: klip -> narasi -> 9:16 + 16:9")
    p.add_argument("--clips", type=int, default=6)
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-notify", action="store_true")
    p.set_defaults(func=cmd_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose)
    try:
        return args.func(args)
    except StudioError as exc:
        LOG.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        print("Dihentikan.")
        return 130
