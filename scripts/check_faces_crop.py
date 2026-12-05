"""فحص جودة على القص نفسه (سريع، من غير نت): بيرفض القص اللي فيه وش تاني
بنفس الحجم، أو اللي وشه صغير أوي عشان يبان في دايرة ٥٦ بكسل."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, "scripts")
import build_tow_photos as tp  # noqa: E402
import face_pipeline as F  # noqa: E402

ROOT = F.FACES.parents[2]
SECOND_RATIO = 0.55
MIN_CROP_FACE = 70
MIN_FRAME_SHARE = 0.03   # مساحة الوش من كادر الصورة الأصلية


def main():
    only = sys.argv[1].split(",") if len(sys.argv) > 1 and sys.argv[1] else None
    faces = json.loads(F.FACES.read_text(encoding="utf-8"))
    qf = F.DATA / "faces_rejected.json"
    quar = json.loads(qf.read_text(encoding="utf-8")) if qf.exists() else {}
    names = only or list(faces)
    rej = 0
    for n in names:
        rec = faces.get(n) or {}
        if not rec.get("src"):
            continue
        p = ROOT / "api" / "static" / rec["src"].lstrip("/")
        if not p.exists():
            continue
        img = Image.open(p).convert("RGB")
        g = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2GRAY)
        fs = sorted(tp.CASCADE.detectMultiScale(g, 1.05, 4, minSize=(40, 40)),
                    key=lambda f: -f[2] * f[3])
        why = None
        if len(fs) >= 2 and fs[1][2] >= SECOND_RATIO * fs[0][2]:
            why = "second face in the crop (%d vs %d)" % (fs[1][2], fs[0][2])
        elif not fs:
            why = "no clear face in the crop"
        elif fs[0][2] < MIN_CROP_FACE:
            why = "face too small in the crop (%d px)" % fs[0][2]
        sw, sh = rec.get("src_w"), rec.get("src_h")
        fp = rec.get("face_px") or 0
        if why is None and sw and sh and fp:
            share = (fp * fp) / float(sw * sh)
            if share < MIN_FRAME_SHARE:
                why = "face is %.1f%% of the original frame" % (share * 100)
        if why:
            quar[n] = {"name": n, "why": why, "was": rec.get("src"), "source": rec.get("credit")}
            faces.pop(n, None)
            rej += 1
    F.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    qf.write_text(json.dumps(quar, ensure_ascii=False, indent=1), encoding="utf-8")
    print("checked", len([n for n in names if (faces.get(n) or {}).get("src")]), "rejected", rej)


if __name__ == "__main__":
    main()
