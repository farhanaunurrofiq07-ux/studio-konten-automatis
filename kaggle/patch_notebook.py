"""Salin notebook ke folder push dan buat pemanggilan tahan tanpa argumen fps."""
import json
import shutil
from pathlib import Path

src = Path("kaggle/wan22_klip_kaggle.ipynb")
dst = Path("kaggle/push/wan22_klip_kaggle.ipynb")
shutil.copyfile(src, dst)

nb = json.loads(dst.read_text(encoding="utf-8"))
changed = 0
for cell in nb["cells"]:
    if cell["cell_type"] != "code":
        continue
    text = "".join(cell["source"])
    if "kw = dict(" in text and "num_inference_steps=CFG[\"steps\"]" in text:
        text = text.replace(
            '        num_frames=CFG["num_frames"], fps=CFG["fps"],\n',
            '        num_frames=CFG["num_frames"],\n',
        )
        text = text.replace(
            "    if shot[\"start_image\"].strip():",
            '    if not CFG.get("_no_fps"):\n        kw["fps"] = CFG["fps"]\n'
            "    if shot[\"start_image\"].strip():",
        )
        text = text.replace(
            "        frames = buat_klip(shot)\n",
            "        try:\n"
            "            frames = buat_klip(shot)\n"
            "        except TypeError as exc:\n"
            "            if \"fps\" not in str(exc):\n"
            "                raise\n"
            "            print(\"pipeline tidak menerima fps, ulangi tanpa fps\")\n"
            "            CFG[\"_no_fps\"] = True\n"
            "            frames = buat_klip(shot)\n",
        )
        cell["source"] = text.splitlines(keepends=True)
        changed += 1
dst.write_text(json.dumps(nb, indent=1), encoding="utf-8")
print("sel diubah:", changed)
print("ukuran:", dst.stat().st_size)
