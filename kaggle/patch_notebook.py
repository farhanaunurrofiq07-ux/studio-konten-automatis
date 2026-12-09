"""Buat salinan notebook untuk Kaggle: shot list ditulis langsung di notebook.

Kaggle tidak ikut membawa shots.csv dari folder push, jadi shot list harus ada
di dalam sel. Skrip ini juga membuat pemanggilan tahan tanpa argumen fps.
"""
import json
import shutil
from pathlib import Path

PROMPT = (
    "bright morning daylight, close-up of a hand plugging a white charging cable "
    "into a smartphone lying on a light wooden desk, soft window light, clean "
    "minimal room, slow dolly in, shallow depth of field, photorealistic, "
    "35mm film grain, well lit, evenly exposed"
)
NEGATIVE = (
    "dark, underexposed, black frame, blurry, cartoon, illustration, watermark, "
    "text, deformed hands, extra limbs"
)

SHOT_CELL = f'''import pandas as pd

SHOTS = [
    {{
        "id": "001",
        "prompt": (
            "{PROMPT}"
        ),
        "negative": "{NEGATIVE}",
        "start_image": "",
        "seed": "",
    }},
]

shots = pd.DataFrame(SHOTS)
print(len(shots), "shot siap")
print(shots[["id", "seed"]].to_string())
'''

src = Path("kaggle/wan22_klip_kaggle.ipynb")
dst = Path("kaggle/push/wan22_klip_kaggle.ipynb")
shutil.copyfile(src, dst)

nb = json.loads(dst.read_text(encoding="utf-8"))
patched = {"shot": 0, "fps": 0, "zip": 0}

for cell in nb["cells"]:
    if cell["cell_type"] != "code":
        continue
    text = "".join(cell["source"])

    # 1. Shot list langsung di notebook.
    if 'shots_csv' in text and 'pd.read_csv' in text:
        cell["source"] = SHOT_CELL.splitlines(keepends=True)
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
print("sel diubah:", patched)
print("ukuran:", dst.stat().st_size)
