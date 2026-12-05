"""ساق كومنز: بيدور على ملفات الصور باسم اللاعب في ويكيميديا كومنز،
وبياخد أول صورة فيها وش واحد واضح، بترخيصها ومؤلفها ولينك صفحة الملف."""
import argparse
import io
import json
import os
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import face_pipeline as F  # noqa: E402
import build_tow_photos as tp  # noqa: E402
import build_faces as bf  # noqa: E402

API = "https://commons.wikimedia.org/w/api.php"
UA = F.IMG_UA
SECOND_RATIO = 0.55
MIN_FACE_PX = 70
MIN_FRAME_SHARE = 0.015


def search_files(name, limit=6):
    q = {"action": "query", "format": "json", "generator": "search",
         "gsrsearch": '%s filetype:bitmap' % name, "gsrnamespace": "6", "gsrlimit": str(limit),
         "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": "800"}
    url = API + "?" + urllib.parse.urlencode(q)
    try:
        raw = F._get(url, ua=UA)
        d = json.loads(raw.decode("utf-8"))
    except Exception:
        return []
    pages = (d.get("query") or {}).get("pages") or {}
    out = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [{}])[0]
        if not ii.get("thumburl"):
            continue
        em = ii.get("extmetadata") or {}
        out.append({"title": p.get("title"), "url": ii["thumburl"],
                    "full": ii.get("url"), "w": ii.get("width"), "h": ii.get("height"),
                    "license": (em.get("LicenseShortName") or {}).get("value"),
                    "artist": (em.get("Artist") or {}).get("value")})
    out.sort(key=lambda x: -(x.get("w") or 0))
    return out


def try_one(name):
    for cand in search_files(name):
        try:
            raw = F._get(cand["url"], ua=UA)
            img = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:
            continue
        g = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2GRAY)
        fs = sorted(tp.CASCADE.detectMultiScale(g, 1.08, 5, minSize=(MIN_FACE_PX, MIN_FACE_PX)),
                    key=lambda f: -f[2] * f[3])
        if not fs:
            continue
        if len(fs) >= 2 and fs[1][2] >= SECOND_RATIO * fs[0][2]:
            continue                      # صورة جماعية
        face = fs[0]
        share = (face[2] * face[3]) / float(img.width * img.height)
        if share < MIN_FRAME_SHARE:
            continue
        sq, box = tp.crop_face(img, face)
        bf.FACES.mkdir(parents=True, exist_ok=True)
        out = bf.FACES / (bf.slugify(name) + ".jpg")
        sq.resize((bf.SIZE, bf.SIZE), Image.LANCZOS).save(out, format="JPEG", quality=86, optimize=True)
        artist = cand.get("artist") or ""
        import re
        artist = re.sub("<[^>]+>", "", artist).strip()[:120]
        page = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote((cand["title"] or "").replace(" ", "_"))
        return name, {"src": "/faces/" + out.name, "credit": page, "source": page, "from": "commons",
                      "file": (cand["title"] or "").replace("File:", ""),
                      "license": cand.get("license") or "", "author": artist,
                      "face_px": int(face[2]), "box": box,
                      "src_w": img.width, "src_h": img.height, "frame_share": round(share, 5)}
    return name, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=90)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    faces = json.loads(F.FACES.read_text(encoding="utf-8"))
    rej = {}
    qf = F.DATA / "faces_rejected.json"
    if qf.exists():
        rej = json.loads(qf.read_text(encoding="utf-8"))
    names = F.names_on_site()
    todo = [(n, names.get(n, "")) for n in F.transfer_order()
            if not (faces.get(n) or {}).get("src") and n not in rej]
    if args.limit:
        todo = todo[:args.limit]
    started = time.time()
    added = 0
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(try_one, n): n for n, _ in todo}
        for fut in as_completed(futs):
            n, fr = fut.result()
            done += 1
            if fr:
                faces[n] = fr
                added += 1
            if done % 10 == 0:
                F.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True),
                                   encoding="utf-8")
                print("done", done, "added", added, "%.0fs" % (time.time() - started), flush=True)
            if time.time() - started > args.seconds - 4:
                for f in futs:
                    f.cancel()
                break
    F.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print("faces", len(faces), "+%d" % added, "done", done)


if __name__ == "__main__":
    main()
