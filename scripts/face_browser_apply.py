# -*- coding: utf-8 -*-
"""scripts/face_browser_apply.py — بيحوّل سكرين شوتات دفعات البراوزر لصور لاعبين في المخزن.

بياخد الصور بالترتيب اللي في /tmp/face_browser/manifest.json، بيقصّ خلية كل لاعب، بيكشف الوش،
وبيحفظ الصورة مع مصدرها وترخيصها في data/players/faces.json، وبيشيل الاسم من faces_residue.json.

التشغيل: python scripts/face_browser_apply.py --sheets shot-0.png shot-1.png
"""
import argparse
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import face_pipeline as fp  # noqa: E402
import build_faces as bf  # noqa: E402
import build_tow_photos as tp  # noqa: E402
from PIL import Image  # noqa: E402

CELL = 320
COLS = 3
ROWS = 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheets", nargs="+", required=True)
    args = ap.parse_args()

    man = json.load(open("/tmp/face_browser/manifest.json", encoding="utf-8"))
    faces = json.loads(fp.FACES.read_text(encoding="utf-8")) if fp.FACES.exists() else {}
    cache = json.loads(fp.CACHE.read_text(encoding="utf-8")) if fp.CACHE.exists() else {}
    residue = {}
    if fp.RESIDUE.exists():
        try:
            residue = {r["name"]: r for r in json.loads(fp.RESIDUE.read_text(encoding="utf-8"))}
        except Exception:
            residue = {}

    added = 0
    for entry, sheet in zip(man, args.sheets):
        img = Image.open(sheet).convert("RGB")
        for i, name in enumerate(entry["names"]):
            col, row = i % COLS, i // COLS
            cell = img.crop((col * CELL, row * CELL, (col + 1) * CELL, (row + 1) * CELL))
            face = tp.largest_face(cell)
            if face is None:
                residue[name] = {"name": name, "why": "no readable face in the article image"}
                continue
            sq, box = tp.crop_face(cell, face)
            bf.FACES.mkdir(parents=True, exist_ok=True)
            out = bf.FACES / (bf.slugify(name) + ".jpg")
            sq.resize((bf.SIZE, bf.SIZE), Image.LANCZOS).save(out, format="JPEG", quality=86,
                                                              optimize=True)
            rec = cache.get(name) or {}
            fname = re.sub(r"^\d+px-", "", urllib.parse.unquote((rec.get("img") or "").split("/")[-1]))
            li = fp.licence(fname) if fname else {"license": "", "author": ""}
            lic = li["license"]
            article = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(
                (rec.get("page") or "").replace(" ", "_"))
            faces[name] = {"src": "/faces/" + out.name, "credit": article, "source": article,
                           "from": "article", "file": fname, "license": lic,
                           "author": li["author"],
                           "face_px": int(face[2]), "box": box}
            cache.setdefault(name, {})["src"] = faces[name]["src"]
            residue.pop(name, None)
            added += 1

    fp.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    fp.CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    fp.RESIDUE.write_text(json.dumps(sorted(residue.values(), key=lambda r: r["name"]),
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    print("applied %d faces | residue %d | total %d" % (added, len(residue), len(faces)))


if __name__ == "__main__":
    main()
