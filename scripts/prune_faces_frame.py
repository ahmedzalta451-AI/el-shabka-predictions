"""بيطبّق قاعدة «الوش كبير كفاية في الكادر» على الصور المخزّنة.

الصورة اللي وشها صغير في كادر واسع (صورة جمهور مثلًا) بترجع مونوجرام،
والسجل بيتنقل لملف المرفوضين مع السبب عشان ميتحاولش تاني.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from check_faces_crop import MIN_FRAME_SHARE  # noqa: E402

ROOT = os.path.dirname(HERE)
FACES = os.path.join(ROOT, "data", "players", "faces.json")
REJ = os.path.join(ROOT, "data", "players", "faces_rejected.json")


def main():
    faces = json.load(open(FACES, encoding="utf-8"))
    try:
        rej = json.load(open(REJ, encoding="utf-8"))
    except Exception:
        rej = {}
    moved = []
    for name in list(faces):
        rec = faces[name]
        share = rec.get("frame_share")
        # الصور القديمة اللي معهاش قياس كادر بتفضل زي ما هي
        if share is not None and float(share) < MIN_FRAME_SHARE:
            if isinstance(rej, dict):
                r = dict(rec)
                r["reason"] = "face too small in the frame (%.4f < %.3f)" % (float(share or 0), MIN_FRAME_SHARE)
                rej[name] = r
            else:
                rej.append({"name": name, "reason": "small_in_frame", "frame_share": share})
            del faces[name]
            moved.append((name, share))
    json.dump(faces, open(FACES, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(rej, open(REJ, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("kept", len(faces), "moved", len(moved), "threshold", MIN_FRAME_SHARE)
    for n, s in moved:
        print("  -", n, s)


if __name__ == "__main__":
    main()
