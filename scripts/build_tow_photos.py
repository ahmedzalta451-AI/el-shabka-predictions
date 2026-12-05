# -*- coding: utf-8 -*-
"""scripts/build_tow_photos.py — صور تشكيلة الأسبوع من ويكيميديا كومنز.

الطريقة:
- بيدوّر على كومنز عن ملفات اللاعب (مش صورة صفحة ويكيبيديا بس)، ويجرّب لحد ٨ مرشّحين.
- بيكشف الوش بكاشف OpenCV، وبيختار المرشّح اللي وشه أكبر وأوضح.
- بيقصّ مربّع حوالين الوش (مش من نص الصورة)، وبيسجّل صندوق القص في JSON.
- لو مفيش صورة وشها مقروء، بيرجع None — والصفحة بتحطّ دايرة مصمّمة مكانه.
- الترخيص والمصدر بيتسجّلوا مع كل صورة (ده اللي بيخلّي الاستخدام قانوني).

التشغيل: python scripts/build_tow_photos.py
"""
import base64, io, json, re, urllib.parse, urllib.request
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "players" / "tow_photos.json"
CASCADE = cv2.CascadeClassifier(str(ROOT / "assets" / "haarcascade_frontalface_default.xml"))
UA = {"User-Agent": "el-shabka/1.0 (ahmedzalta451@gmail.com)"}
SIZE = 256
FACE_MARGIN = 2.3          # قد إيه المربّع حوالين الوش
MIN_FACE_PX = 55           # أصغر وش مقبول في الصورة الأصلية
MAX_CANDIDATES = 4

# قصّات مضبوطة بإيد — بتغلب الكاشف لما يغلط.
MANUAL_BOX = {
    # قصّة مضبوطة بإيد (الملف الأصلي كان واضح، والكاشف كان بياخد حتة غلط)
    "Kristoffer Ajer": [274, 31, 204],
}

# ملفات مجرّبة بإيد بتتجرّب الأول (اللي اتأكدنا إن وشها واضح).
PREFERRED = {
    "Antonio Rüdiger": ["File:Antonio Rudiger Ecuador v Germany 25 June 2026-002.jpg",
                        "File:Antonio_Rudiger_Ecuador_v_Germany_25_June_2026-002.jpg"],
    "Raphinha": ["File:Raphinha Brazil V Morocco 13 June 2026-133 (cropped).jpg",
                 "File:Raphinha_Brazil_V_Morocco_13_June_2026-133_(cropped).jpg"],
    "Kristoffer Ajer": ["File:Cel-Zen (5) (cropped).jpg"],
    "James Maddison": ["File:Rangers v Tottenham Hotspur (James Maddison).jpg",
                       "File:Rangers_v_Tottenham_Hotspur_(James_Maddison).jpg"],
}


def api(host, params):
    params = dict(params, format="json", formatversion="2")
    url = "https://%s/w/api.php?%s" % (host, urllib.parse.urlencode(params))
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read().decode())


def strip_accents(x):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", x) if not unicodedata.combining(c))


def surname(name):
    return strip_accents(name).split()[-1].lower()


def commons_candidates(name):
    """ملفات كومنز اللي اسمها فيه اسم اللاعب، الأحدث/الأنسب الأول."""
    out = []
    for query in ('"%s"' % name, name + " portrait", name + " headshot", name):
        try:
            r = api("commons.wikimedia.org", {"action": "query", "list": "search", "srsearch": query,
                                             "srnamespace": "6", "srlimit": "8"})
            for hit in r.get("query", {}).get("search", []):
                t = hit["title"]
                # لازم اسم العيلة يبقى في اسم الملف، وإلا ممكن ناخد صورة حد تاني من نفس الماتش
                if surname(name) not in strip_accents(t).lower():
                    continue
                if t.lower().endswith((".jpg", ".jpeg", ".png")) and t not in out:
                    out.append(t)
        except Exception:  # noqa: BLE001
            continue
    return out[:MAX_CANDIDATES]


def page_image_titles(name):
    out = []
    for host in ("en.wikipedia.org", "de.wikipedia.org"):
        for title in (name, name + " (footballer)"):
            try:
                r = api(host, {"action": "query", "titles": title, "prop": "pageimages", "piprop": "name",
                               "redirects": "1"})
                pg = (r.get("query", {}).get("pages") or [{}])[0]
                if pg.get("pageimage"):
                    out.append("File:" + pg["pageimage"])
            except Exception:  # noqa: BLE001
                continue
    return out


def file_info(title):
    try:
        r = api("commons.wikimedia.org", {"action": "query", "titles": title, "prop": "imageinfo",
                                         "iiprop": "url|size|extmetadata"})
        pg = (r.get("query", {}).get("pages") or [{}])[0]
        ii = (pg.get("imageinfo") or [{}])[0]
        if not ii.get("url"):
            return None
        em = ii.get("extmetadata") or {}
        return {"url": ii["url"], "w": ii.get("width"), "h": ii.get("height"),
                "license": (em.get("LicenseShortName") or {}).get("value"),
                "artist": re.sub("<[^>]+>", "", (em.get("Artist") or {}).get("value") or "").strip()[:120],
                "source": ii.get("descriptionurl"), "file": title}
    except Exception:  # noqa: BLE001
        return None


def largest_face(img):
    """أكبر وش في الصورة. المحاولة الأولى متحفّظة، وبعدها بنخفّف الشروط شوية —
    صور المقالات كتير منها وش كبير مائل، والمتحفّظ بيرفضها وهي سليمة.
    في المحاولات المخفّفة بنطلب إن الوش نفسه ياخد ١٢٪ من عرض الصورة على الأقل،
    عشان ما نمسكش وش واحد من الجنب في صورة جماعية."""
    g = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2GRAY)
    w0 = g.shape[1]
    for scale, neigh, minpx, min_share in ((1.08, 5, MIN_FACE_PX, 0.0),
                                           (1.05, 4, min(MIN_FACE_PX, 60), 0.12),
                                           (1.03, 3, 50, 0.15)):
        faces = CASCADE.detectMultiScale(g, scale, neigh, minSize=(minpx, minpx))
        if len(faces) == 0:
            continue
        best = max(faces, key=lambda f: f[2] * f[3])
        if best[2] >= min_share * w0:
            return best
    return None


def crop_face(img, face):
    x, y, w, h = face
    cx, cy = x + w / 2, y + h / 2
    side = int(w * FACE_MARGIN)
    left = int(max(0, min(cx - side / 2, img.width - side)))
    top = int(max(0, min(cy - side / 2 * 0.95, img.height - side)))
    side = min(side, img.width, img.height)
    return img.crop((left, top, left + side, top + side)), [left, top, side]


def try_candidate(info, name):
    try:
        raw = urllib.request.urlopen(urllib.request.Request(info["url"], headers=UA), timeout=30).read()
        if len(raw) > 40_000_000:
            return None
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    if name in MANUAL_BOX:
        box = MANUAL_BOX[name]
        side = box[2]
        sq = img.crop((box[0], box[1], box[0] + side, box[1] + side))
        return sq, box, 1.0, int(side)
    face = largest_face(img)
    if face is None:
        return None
    x, y, w, h = face
    patch = cv2.cvtColor(np.array(img.crop((x, y, x + w, y + h)).resize((64, 64))), cv2.COLOR_RGB2GRAY)
    if cv2.Laplacian(patch, cv2.CV_64F).var() < 45:   # صورة مهزوزة أو ناعمة أوي
        return None
    sq, box = crop_face(img, face)
    # تأكيد: لازم الكاشف يشوف وش جوه القصّة نفسها، وإلا يبقى ده مش وش (رقم على القميص مثلاً)
    g2 = cv2.cvtColor(np.array(sq), cv2.COLOR_RGB2GRAY)
    inside = CASCADE.detectMultiScale(g2, 1.08, 5, minSize=(40, 40))
    if len(inside) == 0:
        return None
    if max(w for (_, _, w, _) in inside) < 0.30 * sq.width:
        return None
    ratio = face[2] / max(1, box[2])
    return sq, box, ratio, int(face[2])


def main():
    import sys
    only = None
    for a in sys.argv[1:]:
        if a.startswith("--only="):
            only = [x.strip() for x in a.split("=", 1)[1].split("|") if x.strip()]
    xi = json.loads((DATA / "players" / "team_of_week.json").read_text(encoding="utf-8"))["xi"]
    if only:
        xi = [p for p in xi if p["name"] in only]
    out = {}
    if OUT.exists():
        try:
            out = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            out = {}
    for p in xi:
        name, team = p["name"], p["team"]
        titles = PREFERRED.get(name, []) + page_image_titles(name) + commons_candidates(name)
        seen, best = set(), None
        for t in titles:
            if t in seen:
                continue
            seen.add(t)
            info = file_info(t)
            if not info:
                continue
            got = try_candidate(info, name)
            if not got:
                continue
            sq, box, ratio, face_px = got
            # الوش لازم ياخد نص المربّع على الأقل، وإلا مش هيبان على الموبايل
            if ratio < 0.42:
                continue
            # الأهم: أكبر وش بالبكسل. وش صغير مكبّر بيطلع مدهّن على الموبايل.
            if best is None or face_px > best[0]:
                best = (face_px, ratio, sq, box, info)
            if face_px >= 400 and ratio >= 0.45:
                break
        if not best:
            out[name] = {"img": None, "team": team}
            print("FALLBACK", name, "|", team)
            continue
        face_px, ratio, sq, box, info = best
        buf = io.BytesIO()
        sq.resize((SIZE, SIZE), Image.LANCZOS).save(buf, format="JPEG", quality=84, optimize=True)
        out[name] = {"img": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
                     "team": team, "crop": box, "face_ratio": round(ratio, 2), "face_px": face_px,
                     "license": info["license"], "artist": info["artist"],
                     "file": info["file"], "source": info["source"]}
        print("OK      ", name, "|", info["license"], "|", round(ratio, 2), "|", face_px, "px |", info["file"][:52])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    fb = [n for n, v in out.items() if not v.get("img")]
    print("fallbacks:", len(fb), fb)


if __name__ == "__main__":
    main()
