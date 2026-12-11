"""Buat salinan notebook untuk Kaggle: shot list ditulis langsung di notebook.

Kaggle tidak ikut membawa shots.csv dari folder push, jadi shot list harus ada
di dalam sel. Skrip ini juga membuat pemanggilan tahan tanpa argumen fps.

Pakai di GitHub Actions:
  python -m studio scenes --job <id> --limit 1 > scenes.json
  python kaggle/patch_notebook.py --scenes scenes.json --out kaggle/push
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

NEGATIVE = (
    "dark, underexposed, black frame, blurry, cartoon, illustration, watermark, "
    "text, deformed hands, extra limbs"
)

# LoRA 4 langkah untuk Wan 2.2 TI2V-5B. Repo publik, tanpa token Hugging Face.
# Repo lightningx2v tidak punya versi 5B; ini adapter PEFT 4-step yang cocok.
LORA_REPO = "Perflow-Shuai/LongLive-LoRA-Wan2.2-TI2V-5B-nonAR-DMD-main-RGS3-iter1000"
LORA_FILE = "adapter_model.safetensors"
MODE_CEPAT = {
    "steps": 8,
    "num_frames": 81,
    "guidance": 3.5,
    "width": 576,
    "height": 1024,
}
MODE_KUALITAS = {
    "steps": 30,
    "num_frames": 121,
    "guidance": 5.0,
    "width": 704,
    "height": 1280,
}

# Dipakai hanya bila dipanggil tanpa --scenes (uji manual).
PROMPT_CONTOH = (
    "bright morning daylight, close-up of a hand plugging a white charging cable "
    "into a smartphone lying on a light wooden desk, soft window light, clean "
    "minimal room, slow dolly in, shallow depth of field, photorealistic, "
    "35mm film grain, well lit, evenly exposed"
)


def sel_konfigurasi(mode: str) -> str:
    """Baris CFG yang ditambahkan sesudah CFG bawaan notebook."""
    if mode == "cepat":
        nilai = MODE_CEPAT
        return (
            'CFG["mode"] = "cepat"\n'
            f'CFG["steps"] = {nilai["steps"]}\n'
            f'CFG["num_frames"] = {nilai["num_frames"]}\n'
            f'CFG["guidance"] = {nilai["guidance"]}\n'
            f'CFG["width"] = {nilai["width"]}\n'
            f'CFG["height"] = {nilai["height"]}\n'
            f'CFG["lora_repo"] = "{LORA_REPO}"\n'
            f'CFG["lora_file"] = "{LORA_FILE}"\n'
            'print("mode cepat:", CFG["steps"], "steps,", CFG["num_frames"], "frame", CFG["width"], "x", CFG["height"])'
        )
    nilai = MODE_KUALITAS
    return (
        'CFG["mode"] = "kualitas"\n'
        f'CFG["steps"] = {nilai["steps"]}\n'
        f'CFG["num_frames"] = {nilai["num_frames"]}\n'
        f'CFG["guidance"] = {nilai["guidance"]}\n'
        f'CFG["width"] = {nilai["width"]}\n'
        f'CFG["height"] = {nilai["height"]}\n'
        'print("mode kualitas:", CFG["steps"], "steps,", CFG["num_frames"], "frame", CFG["width"], "x", CFG["height"])'
    )


SEL_LORA = '''
# Mode cepat: unduh LoRA 4 langkah saat runtime, tanpa token.
if CFG.get("mode") == "cepat":
    _lora_ok = False
    try:
        import time as _time
        _mulai_lora = _time.time()
        from huggingface_hub import hf_hub_download
        lora_path = hf_hub_download(repo_id=CFG["lora_repo"], filename=CFG["lora_file"])
        print("lora terunduh:", lora_path)
        try:
            pipe_t2v.load_lora_weights(lora_path, weight_name=CFG["lora_file"], adapter_name="cepat")
        except Exception as exc1:
            print("load_lora_weights gagal, coba transformer:", repr(exc1)[:200])
            pipe_t2v.transformer.load_lora_adapter(lora_path, prefix=None, adapter_name="cepat")
        _lora_ok = True
        print(f"LoRA cepat siap dalam {_time.time()-_mulai_lora:.0f} detik")
    except Exception as exc:
        print("LoRA cepat GAGAL:", repr(exc)[:300])
        CFG["mode"] = "kualitas"
        CFG["steps"] = 20
        CFG["num_frames"] = 81
        CFG["guidance"] = 5.0
        print("jatuh ke 20 steps tanpa LoRA")
'''


def sel_shots(scenes: list[dict[str, str]]) -> str:
    shots = []
    for index, scene in enumerate(scenes, start=1):
        prompt = " ".join(str(scene.get("prompt") or PROMPT_CONTOH).split())
        # id dari pemanggil dipakai supaya batch klip tetap bernomor scene aslinya.
        sid = str(scene.get("id") or "").strip() or f"{index:03d}"
        shots.append(
            {
                "id": sid,
                "prompt": prompt,
                "negative": NEGATIVE,
                "start_image": "",
                "seed": "",
            }
        )
    data = json.dumps(shots, ensure_ascii=False, indent=4)
    return (
        "import pandas as pd\n\n"
        f"SHOTS = {data}\n\n"
        "shots = pd.DataFrame(SHOTS)\n"
        'print(len(shots), "scene siap")\n'
        'print(shots[["id"]].to_string())\n'
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenes", default="", help="file JSON hasil `python -m studio scenes`")
    parser.add_argument("--out", default="kaggle/push", help="folder push kernel")

    parser.add_argument("--mode", default="cepat", choices=["cepat", "kualitas"])
    args = parser.parse_args()

    scenes: list[dict[str, str]] = [{"narasi": "", "prompt": PROMPT_CONTOH}]
    if args.scenes:
        data = json.loads(Path(args.scenes).read_text(encoding="utf-8"))
        if not isinstance(data, list) or not data:
            raise SystemExit("File scene kosong atau bukan daftar.")
        scenes = [item for item in data if isinstance(item, dict)]
        tanpa_prompt = [i for i, item in enumerate(scenes, 1) if not item.get("prompt")]
        if tanpa_prompt:
            print(f"Peringatan: scene {tanpa_prompt} tanpa prompt visual, pakai contoh.")

    src = Path("kaggle/wan22_klip_kaggle.ipynb")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / "wan22_klip_kaggle.ipynb"
    shutil.copyfile(src, dst)

    nb = json.loads(dst.read_text(encoding="utf-8"))
    patched = {"shot": 0, "fps": 0, "zip": 0}

    for cell in nb["cells"]:
        if cell["cell_type"] != "code":
            continue
        text = "".join(cell["source"])

        # 1. Shot list langsung di notebook, dari scene job.
        if "shots_csv" in text and "pd.read_csv" in text:
            cell["source"] = sel_shots(scenes).splitlines(keepends=True)
            patched["shot"] += 1
            continue

        # 1b. Mode cepat/kualitas: steps, frame, LoRA.
        if '"out_dir": "clips"' in text and 'CFG = {' in text:
            text = text.replace(
                'out = Path(CFG["out_dir"])',
                sel_konfigurasi(args.mode) + '\nout = Path(CFG["out_dir"])',
            )
            cell["source"] = text.splitlines(keepends=True)
            patched["cfg"] = patched.get("cfg", 0) + 1
            continue

        # 1c. Muat LoRA sesudah model siap (mode cepat).
        if 'print("model siap")' in text:
            text = text.replace('print("model siap")', 'print("model siap")' + SEL_LORA)
            cell["source"] = text.splitlines(keepends=True)
            patched["lora"] = patched.get("lora", 0) + 1
            continue

        # 1d. Catat waktu per klip ke timing.json supaya bisa dibandingkan.
        if "hasil = []" in text and "buat_klip(shot)" in text:
            text = text.replace("hasil = []", "hasil = []\ncatatan_waktu = []", 1)
            text = text.replace(
                "        hasil.append(str(dest))\n    except Exception as e:",
                "        hasil.append(str(dest))\n"
                "        catatan_waktu.append({\"id\": shot[\"id\"], \"detik\": round(time.time()-mulai, 1), \"mode\": CFG.get(\"mode\", \"cepat\")})\n"
                "    except Exception as e:",
            )
            text = text.replace(
                'print(f"{len(hasil)} klip siap di folder {out.resolve()}")',
                'import json as _json\n'
                '(out / "timing.json").write_text(_json.dumps({"mode": CFG.get("mode"), "steps": CFG["steps"], "num_frames": CFG["num_frames"], "klip": catatan_waktu}, indent=2))\n'
                'print(f"{len(hasil)} klip siap di folder {out.resolve()}")',
            )
            # fps tidak diterima semua versi pipeline: pakai fallback yang sama.
            text = text.replace(
                '        num_frames=CFG["num_frames"], fps=CFG["fps"],\n',
                '        num_frames=CFG["num_frames"],\n',
            )
            text = text.replace(
                '    if shot["start_image"].strip():',
                '    if not CFG.get("_no_fps"):\n        kw["fps"] = CFG["fps"]\n'
                '    if shot["start_image"].strip():',
            )
            text = text.replace(
                "        frames = buat_klip(shot)\n",
                "        try:\n"
                "            frames = buat_klip(shot)\n"
                "        except TypeError as exc:\n"
                '            if "fps" not in str(exc):\n'
                "                raise\n"
                '            print("pipeline tidak menerima fps, ulangi tanpa fps")\n'
                '            CFG["_no_fps"] = True\n'
                "            frames = buat_klip(shot)\n",
            )
            cell["source"] = text.splitlines(keepends=True)
            patched["timing"] = patched.get("timing", 0) + 1
            continue

        # 2. fps hanya dikirim kalau pipeline menerimanya.
        if "kw = dict(" in text and 'num_inference_steps=CFG["steps"]' in text:
            text = text.replace(
                '        num_frames=CFG["num_frames"], fps=CFG["fps"],\n',
                '        num_frames=CFG["num_frames"],\n',
            )
            text = text.replace(
                '    if shot["start_image"].strip():',
                '    if not CFG.get("_no_fps"):\n        kw["fps"] = CFG["fps"]\n'
                '    if shot["start_image"].strip():',
            )
            text = text.replace(
                "        frames = buat_klip(shot)\n",
                "        try:\n"
                "            frames = buat_klip(shot)\n"
                "        except TypeError as exc:\n"
                '            if "fps" not in str(exc):\n'
                "                raise\n"
                '            print("pipeline tidak menerima fps, ulangi tanpa fps")\n'
                '            CFG["_no_fps"] = True\n'
                "            frames = buat_klip(shot)\n",
            )
            cell["source"] = text.splitlines(keepends=True)
            patched["fps"] += 1
            continue

        # 3. Sel zip dibuang: kernel pernah mati sesudah klip jadi.
        if "make_archive" in text:
            cell["source"] = ["print('klip siap. Unduh lewat panel Output.')\n"]
            patched["zip"] += 1

    dst.write_text(json.dumps(nb, indent=1), encoding="utf-8")
    print("sel diubah:", patched, "scene:", len(scenes))
    print("ukuran:", dst.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
