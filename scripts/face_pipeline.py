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
import html as html_mod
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
from html.parser import HTMLParser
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
    """ترخيص ملف كومنز والمصوّر بتاعه من extmetadata — المصدر الوحيد اللي بيرجّع الاتنين."""
    out = {"license": "", "author": ""}
    if not file_name:
        return out
    q = urllib.parse.urlencode({"action": "query", "format": "json",
                                "titles": "File:" + file_name,
                                "prop": "imageinfo", "iiprop": "extmetadata"})
    try:
        d = json.loads(_get("https://commons.wikimedia.org/w/api.php?" + q))
        for p in ((d.get("query") or {}).get("pages") or {}).values():
            ii = (p.get("imageinfo") or [{}])[0]
            em = ii.get("extmetadata") or {}
            out["license"] = ((em.get("LicenseShortName") or {}).get("value") or "").strip()
            art = (em.get("Artist") or {}).get("value") or ""
            art = re.sub(r"<[^>]+>", " ", art)
            art = html_mod.unescape(art)
            art = re.sub(r"\s+", " ", art).strip(" ,;·-")
            out["author"] = art[:90]
            break
    except Exception:
        pass
    return out


def _club_url(team):
    try:
        return (json.loads(CLUBS.read_text(encoding="utf-8")) or {}).get(team) or ""
    except FileNotFoundError:
        return ""


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", s.lower())


class _Node(object):
    __slots__ = ("tag", "attrs", "kids", "up")

    def __init__(self, tag, attrs, up):
        self.tag = tag
        self.attrs = attrs
        self.kids = []
        self.up = up


class _Tree(HTMLParser):
    """شجرة HTML خفيفة من غير أي مكتبة برّه: عشان نعرف الصورة جوه أي بلوك بالظبط."""
    VOID = {"img", "br", "meta", "link", "input", "hr", "source", "area", "base"}

    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.root = _Node("#root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = _Node(tag, dict(attrs), self.cur)
        self.cur.kids.append(n)
        if tag not in self.VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.kids.append(_Node(tag, dict(attrs), self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.up
        if n is not None and n.up is not None:
            self.cur = n.up

    def handle_data(self, data):
        if data.strip():
            self.cur.kids.append(data)


def _text(node):
    out = []
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, str):
            out.append(n)
        else:
            stack.extend(reversed(n.kids))
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def _imgs(node):
    out = []
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, str) or n.tag != "img":
            if not isinstance(n, str):
                stack.extend(n.kids)
            continue
        src = n.attrs.get("src") or n.attrs.get("data-src") or n.attrs.get("data-lazy-src") or ""
        if not src and n.attrs.get("srcset"):
            src = n.attrs["srcset"].split(",")[0].strip().split(" ")[0]
        src = (src or "").replace("&amp;", "&").strip()
        low = src.lower()
        if not src or low.startswith("data:") or ".svg" in low or "logo" in low \
                or "icon" in low or "crest" in low or "badge" in low or "placeholder" in low \
                or "background" in low or "sprite" in low or "pattern" in low \
                or "silhouette" in low or "avatar" in low or "no-photo" in low \
                or "nophoto" in low or "default" in low or "flag" in low:
            continue
        out.append(src)
    return out


def _club_cards(html):
    """كل بلوك في الصفحة نصّه قصير وجواه صورة واحدة: كارت اللاعب، مش الصفحة كلها."""
    t = _Tree()
    try:
        t.feed(html)
    except Exception:
        return []
    cards = []
    stack = [(t.root, 0)]
    while stack:
        node, depth = stack.pop()
        txt = _text(node)
        if len(txt) <= 140 and txt:
            imgs = _imgs(node)
            # الصورة الواحدة ممكن تيجي مرتين بأحجام مختلفة (responsive) — المهم صورة واحدة مختلفة
            uniq = []
            for i in imgs:
                if i.split("?")[0] not in [u.split("?")[0] for u in uniq]:
                    uniq.append(i)
            if len(uniq) == 1:
                cards.append((txt, uniq[0], depth))
        for k in node.kids:
            if not isinstance(k, str):
                stack.append((k, depth + 1))
    return cards


def club_image(name, team):
    """صورة اللاعب من صفحة فريقه الرسمية — من كارت اللاعب نفسه، مش من اسم ملف.

    الشرط: البلوك اللي فيه الصورة لازم يكون نصه قصير (كارت واحد) وفيه اسمنا بالكامل
    ككلمات، وإلا الاسم بيروح للريسيديو. مفيش تخمين للينكات: اللي مش في
    club_squads.json بيتخطّى.
    """
    url = _club_url(team)
    if not url:
        return None, None, ""
    try:
        html = _get(url).decode("utf-8", "ignore")
    except Exception:
        return None, None, ""
    words = [_norm(w) for w in re.split(r"\s+", name or "")]
    words = [w for w in words if len(w) > 1]
    if len(words) < 2:
        return None, None, ""
    best = None
    for txt, src, depth in _club_cards(html):
        raw_words = [w for w in re.split(r"[^\w'’.-]+", txt) if w]
        card_words = [_norm(w) for w in raw_words]
        if not all(w in card_words for w in words):
            continue
        if len(card_words) > 12:
            continue
        num = ""
        for w in raw_words:
            if w.isdigit() and 1 <= int(w) <= 99:
                num = w
                break
        key = (depth, -len(card_words))
        if best is None or key > best[0]:
            best = (key, src, num)
    if not best:
        return None, None, ""
    src = best[1]
    if src.startswith("//"):
        src = "https:" + src
    elif src.startswith("/"):
        src = url.split("/", 3)[0] + "//" + url.split("/")[2] + src
    return src, url, best[2]


def transfer_order():
    """أسماء لاعبي صفحة الانتقالات بترتيب الصفحة: الأكثر احتمالاً للرحيل الأول."""
    try:
        tr = json.loads((DATA.parent / "transfer.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    return [p["name"] for p in tr.get("players", []) if p.get("name")]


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
    try:
        tr = json.loads((DATA.parent / "transfer.json").read_text(encoding="utf-8"))
        for p in tr.get("players", []):
            add(p.get("name"), p.get("club"))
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
    todo = [(n, names.get(n, "")) for n in transfer_order() if not (faces.get(n) or {}).get("src")]
    _seen = {n for n, _ in todo}
    todo += [(n, t) for n, t in sorted(names.items())
             if not (faces.get(n) or {}).get("src") and n not in _seen]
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
            li = licence(fname)
            lic = li["license"]
            article = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(
                (rec.get("page") or "").replace(" ", "_"))
            faces[name] = {"src": "/faces/" + out.name, "credit": article, "source": article,
                           "from": "article", "file": fname, "license": lic,
                           "author": li["author"],
                           "face_px": int(face[2]), "box": box}
            cache[name]["src"] = faces[name]["src"]
            cache[name]["license"] = lic
            cache[name]["author"] = li["author"]
            residue.pop(name, None)
            added += 1
        except Exception as e:
            # ساق صفحة النادي: من غير براوزر، وبتشتغل أوتوماتيك في الريترين.
            csrc, cpage, cnum = club_image(name, team)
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
                                       "license": "", "author": "", "number": cnum,
                                       "face_px": int(face[2]), "box": box}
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
