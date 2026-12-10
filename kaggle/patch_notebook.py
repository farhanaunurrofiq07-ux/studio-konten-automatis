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

# Dipakai hanya bila dipanggil tanpa --scenes (uji manual).
PROMPT_CONTOH = (
    "bright morning daylight, close-up of a hand plugging a white charging cable "
    "into a smartphone lying on a light wooden desk, soft window light, clean "
    "minimal room, slow dolly in, shallow depth of field, photorealistic, "
    "35mm film grain, well lit, evenly exposed"
)


def sel_shots(scenes: list[dict[str, str]]) -> str:
    shots = []
    for index, scene in enumerate(scenes, start=1):
        prompt = " ".join(str(scene.get("prompt") or PROMPT_CONTOH).split())
        shots.append(
            {
                "id": f"{index:03d}",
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
