"""تمريرة جودة على صور اللاعبين: بترفض الصورة اللي فيها وش تاني بنفس الحجم،
والصورة اللي وشها صغير أوي عشان يبان في دايرة ٥٦ بكسل.

المرفوض بيخرج من faces.json (الكارت بيرجع للمونوجرام) وبينزل في ملف حجر بقراره.
"""
import argparse
import io
import json
import os
import sys
import time

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, "scripts")
import face_pipeline as F  # noqa: E402
import build_tow_photos as tp  # noqa: E402

QUAR = F.DATA / "faces_rejected.json"
SECOND_RATIO = 0.55     # وش تاني ≥ ٥٥٪ من حجم الوش الرئيسي = صورة جماعية
MIN_FACE_PX = 70        # أصغر من كده بيتلخبط في دايرة ٥٦ بكسل
MIN_SHARE = 0.03        # الوش لازم ياخد ٣٪ من أقصر ضلع في الصورة على الأقل


def all_faces(img):
    g = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2GRAY)
    faces = tp.CASCADE.detectMultiScale(g, 1.05, 4, minSize=(40, 40))
    return sorted(faces, key=lambda f: -f[2] * f[3])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=90)
    ap.add_argument("--names", default="")
    args = ap.parse_args()

    faces = json.loads(F.FACES.read_text(encoding="utf-8"))
    cache = json.loads(F.CACHE.read_text(encoding="utf-8"))
    quar = json.loads(QUAR.read_text(encoding="utf-8")) if QUAR.exists() else {}
    todo = [n.strip() for n in args.names.split(",") if n.strip()] or list(faces)
    started = time.time()
    checked = rejected = 0
    for name in todo:
        if time.time() - started > args.seconds:
            break
        rec = faces.get(name) or {}
        if not rec.get("src"):
            continue
        checked += 1
        why = None
        if (rec.get("face_px") or 0) < MIN_FACE_PX:
            why = "face too small in frame (%s px)" % rec.get("face_px")
        else:
            url = (cache.get(name) or {}).get("img")
            if url:
                try:
                    raw = None
                    for cand in (F.to_original(url), url):
                        try:
                            raw = F._get(cand, ua=F.IMG_UA)
                            break
                        except Exception:
                            continue
                    img = Image.open(io.BytesIO(raw)).convert("RGB")
                    fs = all_faces(img)
                    if len(fs) >= 2 and fs[1][2] >= SECOND_RATIO * fs[0][2]:
                        why = "second face in frame (%d px vs %d px)" % (fs[1][2], fs[0][2])
                    elif fs and fs[0][2] / min(img.width, img.height) < MIN_SHARE:
                        why = "face is a small part of the frame"
                except Exception as e:
                    why = None   # مش قادرين نتحقق → بنسيبها زي ما هي
        if why:
            quar[name] = {"name": name, "why": why, "was": rec.get("src"),
                          "source": rec.get("credit"), "at": time.time()}
            faces.pop(name, None)
            rejected += 1
    F.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    QUAR.write_text(json.dumps(quar, ensure_ascii=False, indent=1), encoding="utf-8")
    print("checked %d, rejected %d, faces left %d, %.0fs" % (checked, rejected, len(faces),
                                                             time.time() - started))


if __name__ == "__main__":
    main()
