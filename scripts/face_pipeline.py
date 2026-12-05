# -*- coding: utf-8 -*-
"""scripts/face_pipeline.py — صور اللاعبين، شغل يومي مش تصليح مرة واحدة.

كل اسم بيظهر في أي حتة على الموقع (تشكيلات الجولة، تشكيلة الأسبوع، تشكيلة الموسم، الجوايز) ومالوش صورة:
بنلاقي مقاله على ويكيبيديا، بناخد صورة المقال نفسه، بنقصّ الوش، وبنحفظ الصورة مع مصدرها وترخيصها.
اللي بيفشل بيتكتب في data/players/faces_residue.json مع السبب، وبيفضل دايرة مصمّمة لحد ما يتعمله صورة.

كل نتيجة بتتحفظ في كاش (data/players/face_cache.json) فمفيش اسم بيتدوّر عليه مرتين.

التشغيل:
  python scripts/face_pipeline.py                 # شغل عادي: حد أقصى 30 صورة جديدة و٤ دقايق
  python scripts/face_pipeline.py --max-new 5 --max-seconds 60
  python scripts/face_pipeline.py --from-cache    # محاولة تنزيل اللي اتحلّ قبل كده بس، من غير أي بحث جديد
"""
import argparse
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_faces as bf  # noqa: E402
import build_tow_photos as tp  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "players"
CACHE = DATA / "face_cache.json"
RESIDUE = DATA / "faces_residue.json"
CLUBS = DATA / "club_squads.json"
FACES = DATA / "faces.json"
CORE = "https://api.wikimedia.org/core/v1/wikipedia/en"
UA = "ElShabkaSite/1.0 (https://el-shabka-predictions-api.vercel.app; contact: elshabka@example.com)"
IMG_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/124.0 Safari/537.36")
BAD = ("flag_of", "icon", "logo", "question_book", "edit-", "commons-logo", "wikidata",
       ".svg", "symbol", "ambox", "folder")


def _get(url, ua=UA, timeout=20, tries=(0, 3, 8)):
    for i, wait in enumerate(tries):
        if wait:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua,
                                                       "Referer": "https://en.wikipedia.org/"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 429, 500, 502, 503) and i < len(tries) - 1:
                continue
            raise
    raise RuntimeError("blocked")


def _tokens(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).split()


def resolve(name, team=""):
    """بندوّر على مقال اللاعب نفسه. الشرط إن الوصف بيقول footballer/soccer."""
    q = urllib.parse.urlencode({"q": name + " footballer", "limit": 6})
    d = json.loads(_get(CORE + "/search/page?" + q))
    best = None
    for p in d.get("pages", []):
        title = p.get("title", "")
        tn, nn = _tokens(title), _tokens(name)
        desc = (p.get("description") or "").lower()
        score = 0
        if tn == nn:
            score += 10
        if set(nn) & set(tn):
            score += 3
        if tn and nn and tn[-1] == nn[-1]:
            score += 5
        if "football" in desc or "soccer" in desc:
            score += 6
        if best is None or score > best[0]:
            best = (score, p)
    if not best or best[0] < 6:
        return None
    return best[1]


def lead_image(title):
    body = _get(CORE + "/page/" + urllib.parse.quote(title.replace(" ", "_")) + "/html")
    body = body.decode("utf-8", "ignore")
    for m in re.finditer(r'<img[^>]+src="([^"]+)"', body):
        s = m.group(1)
        low = s.lower()
        if any(b in low for b in BAD):
            continue
        if "/thumb/" not in low and "/commons/" not in low:
            continue
        if not re.search(r"\.(jpe?g|png)", low.split("?")[0]):
            continue
        s = ("https:" + s) if s.startswith("//") else s
        return s.split("?")[0]
    return None


def to_original(u):
    """thumb.wikimedia.org/wikipedia/<wiki>/thumb/a/ab/<File>/250px-<File> -> upload.wikimedia.org/..."""
    m = re.match(r"https://thumb\.wikimedia\.org/wikipedia/([a-z]+)/thumb/([0-9a-f])/"
                 r"([0-9a-f]{2})/([^/]+)/\d+px-", u)
    if m:
        wiki, a, ab, f = m.groups()
        return "https://upload.wikimedia.org/wikipedia/%s/%s/%s/%s" % (wiki, a, ab, f)
    return u.replace("thumb.wikimedia.org", "upload.wikimedia.org")


def licence(file_name):
    """ترخيص ملف كومنز من extmetadata — المصدر الوحيد اللي بيرجّع اسم الترخيص."""
    if not file_name:
        return ""
    q = urllib.parse.urlencode({"action": "query", "format": "json",
                                "titles": "File:" + file_name,
                                "prop": "imageinfo", "iiprop": "extmetadata"})
    try:
        d = json.loads(_get("https://commons.wikimedia.org/w/api.php?" + q))
        for p in ((d.get("query") or {}).get("pages") or {}).values():
            ii = (p.get("imageinfo") or [{}])[0]
            em = ii.get("extmetadata") or {}
            return ((em.get("LicenseShortName") or {}).get("value") or "").strip()
    except Exception:
        return ""
    return ""


def _club_url(team):
    try:
        return (json.loads(CLUBS.read_text(encoding="utf-8")) or {}).get(team) or ""
    except FileNotFoundError:
        return ""


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", s.lower())


def club_image(name, team):
    """بندوّر على صورة اللاعب في صفحة فريقه الرسمية: اسم الملف لازم يكون فيه اسمه.

    مفيش تخمين للينكات: اللي مش في club_squads.json بيتخطّى ويروح للريسيديو.
    """
    url = _club_url(team)
    if not url:
        return None, None
    try:
        html = _get(url).decode("utf-8", "ignore")
    except Exception:
        return None, None
    toks = [t for t in re.split(r"[^A-Za-z\u00C0-\u024F]+", name) if len(t) > 2]
    if not toks:
        return None, None
    want = [_norm(t) for t in toks[-2:]]
    srcs = re.findall(r'<img[^>]+src="([^"]+)"', html) + re.findall(r'data-src="([^"]+)"', html)
    for src in srcs:
        src = src.replace("&amp;", "&")
        base = _norm(src.split("?")[0].split("/")[-1])
        if all(w in base for w in want):
            if src.startswith("/"):
                src = url.split("/", 3)[0] + "//" + url.split("/")[2] + src
            return src, url
    return None, None


def names_on_site():
    """كل الأسماء اللي بتظهر على الموقع، بفريقها."""
    out = {}

    def add(n, t=""):
        if n:
            out.setdefault(n, t or "")

    try:
        fo = json.loads((DATA / "formations.json").read_text(encoding="utf-8"))
        for L in fo.get("leagues", []):
            for w in L.get("windows", []):
                for p in w.get("xi", []):
                    add(p.get("name"), p.get("team"))
            for p in (L.get("season") or {}).get("xi", []):
                add(p.get("name"), p.get("team"))
    except FileNotFoundError:
        pass
    try:
        tw = json.loads((DATA / "team_of_week.json").read_text(encoding="utf-8"))

        def walk(o):
            if isinstance(o, dict):
                if "name" in o and "team" in o:
                    add(o.get("name"), o.get("team"))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)

        walk(tw)
    except FileNotFoundError:
        pass
    try:
        aw = json.loads((DATA / "player_awards.json").read_text(encoding="utf-8"))
        for L in aw.get("leagues", []):
            for kind in ("matchday", "month"):
                for it in (L.get(kind) or {}).get("history", []):
                    w = it.get("winner") or {}
                    add(w.get("name"), w.get("team"))
                    for p in (it.get("top3") or [])[:3]:
                        add(p.get("name"), p.get("team"))
            latest = (L.get("season") or {}).get("latest") or {}
            w = latest.get("winner") or {}
            add(w.get("name"), w.get("team"))
            for p in (latest.get("top") or [])[:3]:
                add(p.get("name"), p.get("team"))
    except FileNotFoundError:
        pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-new", type=int, default=30)
    ap.add_argument("--max-seconds", type=int, default=240)
    ap.add_argument("--from-cache", action="store_true", help="retry cached resolutions only")
    args = ap.parse_args()

    faces = json.loads(FACES.read_text(encoding="utf-8")) if FACES.exists() else {}
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    residue = {}
    if RESIDUE.exists():
        try:
            residue = {r["name"]: r for r in json.loads(RESIDUE.read_text(encoding="utf-8"))}
        except Exception:
            residue = {}

    names = names_on_site()
    todo = [(n, t) for n, t in sorted(names.items()) if not (faces.get(n) or {}).get("src")]
    started = time.time()
    added = 0
    tried = 0

    for name, team in todo:
        if added >= args.max_new or time.time() - started > args.max_seconds:
            break
        rec = cache.get(name) or {}
        if rec.get("src") and (faces.get(name) or {}).get("src") is None:
            pass
        if not rec.get("img") and not rec.get("none"):
            if args.from_cache:
                continue
            tried += 1
            try:
                page = resolve(name, team)
                if not page:
                    cache[name] = {"none": True, "why": "no footballer article", "at": time.time()}
                    residue[name] = {"name": name, "team": team, "why": "no footballer article"}
                    continue
                img = lead_image(page["title"])
                if not img:
                    cache[name] = {"none": True, "why": "article has no image", "page": page["title"],
                                   "at": time.time()}
                    residue[name] = {"name": name, "team": team, "why": "article has no image",
                                     "page": page["title"]}
                    continue
                cache[name] = {"page": page["title"], "img": img, "at": time.time()}
            except Exception as e:
                cache[name] = {"none": True, "why": "resolve failed: %s" % type(e).__name__,
                               "at": time.time()}
                residue[name] = {"name": name, "team": team, "why": "resolve failed"}
                continue
        rec = cache[name]
        if not rec.get("img"):
            continue
        tried += 1
        try:
            raw = None
            for cand in (to_original(rec["img"]), rec["img"]):
                try:
                    raw = _get(cand, ua=IMG_UA)
                    break
                except Exception:
                    continue
            if raw is None:
                raise RuntimeError("download blocked")
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            face = tp.largest_face(img)
            if face is None:
                residue[name] = {"name": name, "team": team, "why": "no readable face in the article image",
                                 "page": rec.get("page")}
                cache[name]["needs_box"] = True
                continue
            sq, box = tp.crop_face(img, face)
            bf.FACES.mkdir(parents=True, exist_ok=True)
            out = bf.FACES / (bf.slugify(name) + ".jpg")
            sq.resize((bf.SIZE, bf.SIZE), Image.LANCZOS).save(out, format="JPEG", quality=86,
                                                              optimize=True)
            fname = re.sub(r"^\d+px-", "", urllib.parse.unquote(rec["img"].split("/")[-1]))
            lic = licence(fname)
            article = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(
                (rec.get("page") or "").replace(" ", "_"))
            faces[name] = {"src": "/faces/" + out.name, "credit": article, "source": article,
                           "from": "article", "file": fname, "license": lic,
                           "face_px": int(face[2]), "box": box}
            cache[name]["src"] = faces[name]["src"]
            cache[name]["license"] = lic
            residue.pop(name, None)
            added += 1
        except Exception as e:
            # ساق صفحة النادي: من غير براوزر، وبتشتغل أوتوماتيك في الريترين.
            csrc, cpage = club_image(name, team)
            if csrc:
                try:
                    raw = _get(csrc, ua=IMG_UA)
                    img = Image.open(io.BytesIO(raw)).convert("RGB")
                    face = tp.largest_face(img)
                    if face is not None:
                        sq, box = tp.crop_face(img, face)
                        bf.FACES.mkdir(parents=True, exist_ok=True)
                        out = bf.FACES / (bf.slugify(name) + ".jpg")
                        sq.resize((bf.SIZE, bf.SIZE), Image.LANCZOS).save(
                            out, format="JPEG", quality=86, optimize=True)
                        faces[name] = {"src": "/faces/" + out.name, "credit": cpage, "source": cpage,
                                       "from": "club", "file": csrc.split("/")[-1][:80],
                                       "license": "", "face_px": int(face[2]), "box": box}
                        cache[name]["src"] = faces[name]["src"]
                        residue.pop(name, None)
                        added += 1
                        continue
                except Exception:
                    pass
            residue[name] = {"name": name, "team": team, "why": "download blocked" if
                             "blocked" in str(e) else "download failed: %s" % type(e).__name__,
                             "page": rec.get("page"), "club_page": bool(_club_url(team))}

    FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    RESIDUE.write_text(json.dumps(sorted(residue.values(), key=lambda r: r["name"]),
                                  ensure_ascii=False, indent=1), encoding="utf-8")
    with_face = sum(1 for n in names if (faces.get(n) or {}).get("src"))
    print("faces: %d of %d names have a face (+%d this run, %d attempted, %ds) | residue %d"
          % (with_face, len(names), added, tried, int(time.time() - started), len(residue)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
