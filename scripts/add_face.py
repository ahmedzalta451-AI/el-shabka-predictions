# -*- coding: utf-8 -*-
"""scripts/add_face.py — صورة لاعب بتيجي من برّه (المستخدم بيبعتها) بنفس قصّة صور اللاعبين.

بيقصّ مربّع حوالين أكبر وش في الصورة، وبيحفظها ٢٥٦×٢٥٦ في api/static/faces، وبيسجّل المصدر
اللي اتبعتت منه في data/players/faces.json. المصدر بيتسجّل زي ما هو — الصورة مش من مكتبة حرة،
فالسطر اللي تحت الصورة لازم يقول مصدرها الحقيقي.

التشغيل:
  python scripts/add_face.py --name "Egil Selvik" --file /downloads/x.jpg --source "https://..."
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_faces as bf  # noqa: E402
import build_tow_photos as tp  # noqa: E402
from PIL import Image  # noqa: E402


def main():
    args = {}
    it = iter(sys.argv[1:])
    for a in it:
        if a.startswith("--"):
            args[a[2:]] = next(it, "")
    name, path, source = args.get("name"), args.get("file"), args.get("source", "")
    if not name or not path:
        print("usage: --name NAME --file PATH [--source URL]")
        return 1
    img = Image.open(path).convert("RGB")
    boxarg = args.get("box", "")
    if boxarg:
        x, y, side = [int(v) for v in boxarg.split(",")]
        side = min(side, img.width, img.height)
        x = max(0, min(x, img.width - side))
        y = max(0, min(y, img.height - side))
        sq, box = img.crop((x, y, x + side, y + side)), [x, y, side]
        face = (x, y, side, side)
    else:
        face = tp.largest_face(img)
        if face is None:
            print("NO FACE in", path)
            return 2
        sq, box = tp.crop_face(img, face)
    bf.FACES.mkdir(parents=True, exist_ok=True)
    out = bf.FACES / (bf.slugify(name) + ".jpg")
    sq.resize((bf.SIZE, bf.SIZE), Image.LANCZOS).save(out, format="JPEG", quality=86, optimize=True)
    idx = {}
    if bf.OUT.exists():
        idx = json.loads(bf.OUT.read_text(encoding="utf-8"))
    idx[name] = {"src": "/faces/" + out.name, "credit": source, "from": "supplied",
                 "source": source, "file": Path(path).name, "box": box,
                 "face_px": int(face[2]), "size": [img.width, img.height]}
    bf.OUT.write_text(json.dumps(idx, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print("saved", out, "face", face[2], "px of", img.width, "x", img.height)
    return 0


if __name__ == "__main__":
    sys.exit(main())
