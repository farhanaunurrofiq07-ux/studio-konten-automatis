"""Satu kernel Kaggle untuk semua scene (rantai frame).

Dipakai workflow produksi.yml. Satu push, satu antrean.
Saat kernel selesai (atau error), output diambil dan tiap klip baru
dikirim ke Telegram sebagai bukti.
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio import pipeline  # noqa: E402
from studio.notifier import Telegram  # noqa: E402
from studio.storage import load_job  # noqa: E402
from studio.utils import ffmpeg_exe  # noqa: E402

SLUG = "farhanrofiq/wan22-klip"
UKURAN_MIN = 10_000


def run(args: list[str], timeout: int = 180) -> tuple[int, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=str(ROOT))
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, "timeout"
    except OSError as e:
        return -1, str(e)


def kabar(tg: Telegram | None, teks: str) -> None:
    print(teks, flush=True)
    if tg is None:
        return
    try:
        tg.send_message(teks)
    except Exception as e:
        print(f"kabar gagal: {e}", flush=True)


def status_kernel() -> str:
    kode, out = run([sys.executable, "-m", "kaggle", "kernels", "status", SLUG], timeout=120)
    if kode != 0:
        return f"gagal cek status: {out.strip()[:220]}"
    m = re.search(r"KernelWorkerStatus\.(\w+)", out)
    return m.group(1) if m else out.strip()[:120]


def ambil_output(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    tmp = ROOT / "kaggle" / "push" / "_out_wan22"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    run([sys.executable, "-m", "kaggle", "kernels", "output", SLUG, "-p", str(tmp)], timeout=300)
    baru = []
    for mp4 in sorted(tmp.rglob("*.mp4")):
        if mp4.stat().st_size < UKURAN_MIN:
            continue
        nama = mp4.name
        # Jangan anggap file bukti sebagai klip scene.
        if nama.startswith("bukti-") or nama.startswith("_"):
            continue
        dst = folder / nama
        if not dst.exists() or dst.stat().st_size != mp4.stat().st_size:
            shutil.copy2(mp4, dst)
            baru.append(dst)
    # simpan timing/log kalau ada
    for nama in ("timing.json", "wan22-klip.log"):
        for f in tmp.rglob(nama):
            shutil.copy2(f, folder / nama)
    return sorted([p for p in folder.glob("*.mp4") if not p.name.startswith("bukti-") and not p.name.startswith("_")])


def skala_1080(src: Path, dst: Path) -> Path:
    vf = "scale=1080:1920:flags=lanczos:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,format=yuv420p"
    p = subprocess.run(
        [ffmpeg_exe(), "-y", "-i", str(src), "-vf", vf, "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(dst)],
        capture_output=True, text=True, timeout=300,
    )
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "")[-300:])
    return dst


def kirim_bukti(tg: Telegram | None, clip: Path, job_id: str, idx: str) -> str:
    if tg is None:
        return "telegram tidak aktif"
    try:
        sub = clip.parent / "_bukti"; sub.mkdir(parents=True, exist_ok=True); bukti = sub / clip.name
        skala_1080(clip, bukti)
        tg.send_video(bukti, caption=f"BUKTI: scene {idx} job {job_id} jadi ({bukti.stat().st_size // 1024} KB, 1080x1920).")
        return "terkirim"
    except Exception as e:
        return f"gagal kirim: {e}"[:300]


def patch_notebook(job_id: str, mode: str) -> None:
    kode, out = run([sys.executable, "-m", "studio", "scenes", "--job", job_id, "--limit", "0"], timeout=120)
    if kode != 0:
        raise RuntimeError(f"scenes gagal: {out[:300]}")
    scenes = json.loads(out)
    scene_file = ROOT / "kaggle" / "push" / "scenes.json"
    scene_file.parent.mkdir(parents=True, exist_ok=True)
    scene_file.write_text(json.dumps(scenes, ensure_ascii=False, indent=2), encoding="utf-8")
    kode, out = run([
        sys.executable, "kaggle/patch_notebook.py",
        "--scenes", str(scene_file), "--out", "kaggle/push", "--mode", mode,
    ], timeout=120)
    if kode != 0:
        raise RuntimeError(f"patch gagal: {out[:400]}")
    print(out.strip(), flush=True)
    # pastikan metadata slug tetap
    meta_path = ROOT / "kaggle/push/kernel-metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["id"] = SLUG
    meta["title"] = "Wan22 Klip"
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--mode", default="cepat")
    ap.add_argument("--batas-total-detik", type=int, default=7200)
    args = ap.parse_args()

    job = load_job(args.job)
    scenes = pipeline.scenes_for_job(job, 0)
    n = len(scenes)
    folder = ROOT / "clips" / args.job
    folder.mkdir(parents=True, exist_ok=True)

    try:
        tg = Telegram()
    except Exception:
        tg = None

    mode = "cepat" if args.mode != "kualitas" else "cepat"  # paksa cepat sampai stabil
    patch_notebook(args.job, mode)

    kabar(tg, f"Mulai 1 kernel untuk semua scene. Job {args.job}, {n} scene, mode {mode}, slug {SLUG}.")

    # Push harus diterima dulu. Kalau Kaggle balas batas sesi GPU,
    # tunggu dan coba lagi (tanda diterima: status berubah dari COMPLETE lama).
    # Jangan ambil output lama sebelum push diterima.
    waktu_push_mulai = time.time()
    push_diterima = False
    percobaan_push = 0
    while time.time() - waktu_push_mulai < args.batas_total_detik:
        percobaan_push += 1
        kode, out = run([sys.executable, "-m", "kaggle", "kernels", "push", "-p", "kaggle/push"], timeout=300)
        print(out.strip()[-800:], flush=True)
        if kode == 0:
            push_diterima = True
            break
        if re.search(r"quota|maximum|exceeded|limit|batch gpu|session count", out, re.I):
            kabar(tg, f"Job {args.job}: Kaggle menolak push (batas sesi GPU). Pesan asli: {out.strip()[:300]}. Percobaan {percobaan_push}: saya tunggu 2 menit lalu push lagi. Antrean GPU Kaggle memang panjang.")
        else:
            kabar(tg, f"Job {args.job}: push kernel balas error. Pesan asli: {out.strip()[:300]}. Percobaan {percobaan_push}: tunggu 1 menit lalu coba lagi.")
        time.sleep(120 if percobaan_push % 2 == 1 else 60)
    if not push_diterima:
        st0 = status_kernel()
        kabar(tg, f"Job {args.job}: push belum diterima Kaggle sampai batas waktu. Status kernel terakhir: {st0}. Pesan asli terakhir: {out.strip()[:300]}")
        return 2

    kabar(tg, f"Kernel {SLUG} sudah dipush untuk job {args.job}. Menunggu antrean/proses Kaggle (1 antrean untuk semua scene).")

    mulai = time.time()
    terakhir_bukti: set[str] = set()
    # kirim scene yang sudah ada (resume)
    for p in sorted(folder.glob("*.mp4")):
        if p.stat().st_size > UKURAN_MIN and not p.name.startswith(("bukti-", "_")):
            # sudah ada sebelum push: anggap lama, jangan kirim ulang
            terakhir_bukti.add(p.name)

    status_terakhir = "QUEUED"
    while True:
        st = status_kernel()
        status_terakhir = st
        print(f"status: {st}", flush=True)

        # ambil output dan kirim bukti untuk klip baru
        ada = ambil_output(folder)
        for clip in ada:
            if clip.name in terakhir_bukti or clip.stat().st_size <= UKURAN_MIN:
                continue
            terakhir_bukti.add(clip.name)
            idx = clip.stem
            hasil_kirim = kirim_bukti(tg, clip, args.job, idx)
            kabar(tg, f"Scene {idx} job {args.job} jadi ({clip.stat().st_size // 1024} KB). Bukti: {hasil_kirim}.")

        low = st.lower()
        if low == "complete":
            break
        if any(k in low for k in ("error", "cancel", "dead")):
            kabar(tg, f"Kernel {SLUG} berhenti ({st}). Saya ambil klip yang sudah jadi. Error/status asli: {st}")
            ambil_output(folder)
            break
        if "quota" in low or "maximum" in low:
            kabar(tg, f"Job {args.job}: kuota/batas Kaggle terdeteksi. Pesan asli: {st}")
            break
        if time.time() - mulai > args.batas_total_detik:
            kabar(tg, f"Job {args.job}: batas total 2 jam tercapai. Status kernel terakhir: {st}. Klip yang sudah jadi tetap dipakai.")
            ambil_output(folder)
            break
        if "gagal cek status" in low and "404" in low:
            # sesi belum tercatat, anggap antre
            pass
        time.sleep(30)

    ambil_output(folder)
    ada = sorted([p for p in folder.glob("*.mp4") if p.stat().st_size > UKURAN_MIN and not p.name.startswith(("bukti-", "_"))], key=lambda x: x.name)
    timing = folder / "timing.json"
    timing_obj = {}
    if timing.exists():
        try:
            timing_obj = json.loads(timing.read_text(encoding="utf-8"))
        except Exception:
            pass

    # laporan per scene
    jadi_id = {p.stem for p in ada}
    gagal = []
    for i in range(1, n + 1):
        sid = f"{i:03d}"
        if sid not in jadi_id:
            alasan = "tidak ada klip dari kernel"
            for g in (timing_obj.get("gagal") or []):
                if str(g.get("id")) == sid:
                    alasan = str(g.get("error") or alasan)
                    break
            if "queued" in status_terakhir.lower():
                alasan = f"kernel masih antre/timeout antrean Kaggle; {alasan}"
            gagal.append((sid, alasan))

    total = timing_obj.get("total_detik")
    total_txt = f"{int(total)} detik" if isinstance(total, (int, float)) else "tidak tercatat"
    ukuran = ", ".join([f"{p.name}={p.stat().st_size//1024} KB" for p in ada]) or "(tidak ada)"
    jadi_txt = ", ".join(sorted(jadi_id)) or "(tidak ada)"
    gagal_txt = "; ".join([f"{sid}: {alasan[:180]}" for sid, alasan in gagal]) or "(tidak ada)"

    laporan = (
        f"Laporan job {args.job} (1 kernel, rantai frame)\n"
        f"Run kernel: {SLUG}\n"
        f"Status akhir kernel: {status_terakhir}\n"
        f"Scene jadi ({len(ada)}/{n}): {jadi_txt}\n"
        f"Ukuran: {ukuran}\n"
        f"Scene gagal: {gagal_txt}\n"
        f"Total waktu kernel: {total_txt}"
    )
    kabar(tg, laporan[:3900])
    print(laporan, flush=True)
    return 0 if ada else 2


if __name__ == "__main__":
    raise SystemExit(main())
