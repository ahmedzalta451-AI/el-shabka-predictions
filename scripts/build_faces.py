# -*- coding: utf-8 -*-
"""scripts/build_faces.py — صور لاعبين من ويكيميديا كومنز، كملفات على الموقع.

نفس طريقة صور تشكيلة الأسبوع (build_tow_photos.py): بندوّر على ملفات كومنز، بنكشف الوش، بنقصّ مربّع
حوالين أكبر وش، وبنرفض الصورة لو مفيش وش مقروء جواها. اللي مفيش له صورة بيتسجّل كـ null والصفحة بتحطّ
دايرة مصمّمة مكانه.

الفرق إن الصور بتتحفظ كملفات صغيرة في api/static/faces/ والـ JSON بيشاور عليها، عشان الصفحة تحمّل
١١ صورة بس بدل ما تحمّل صور كل الجولات مع بعض.

الترخيص والمصدر بيتسجّلوا مع كل صورة (ده اللي بيخلّي الاستخدام قانوني).

التشغيل: python scripts/build_faces.py [--limit 80] [--rebuild]
يكتب data/players/faces.json و api/static/faces/<slug>.jpg
"""
import hashlib
import json
import os
import re
import sys
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_tow_photos as tp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "players" / "faces.json"
FACES = ROOT / "api" / "static" / "faces"
SIZE = 256
# OpenCV cascade is not thread-safe: one segfault and the whole run dies. Detection is serialised,
# the Wikimedia lookups are not.
LOCK = threading.Lock()
_API_LOCK = threading.Lock()
_LAST_CALL = [0.0]


COMMONS_DOWN = [False]


def api_slow(host, params, tries=2):
    """Wikimedia answers 429 if you hammer it, and a 429 here silently turns into "no photo of Haaland".
    One call at a time, a small gap between them, and a retry with backoff."""
    for i in range(tries):
        with _API_LOCK:
            gap = 0.12 - (time.time() - _LAST_CALL[0])
            if gap > 0:
                time.sleep(gap)
            _LAST_CALL[0] = time.time()
        try:
            return tp.api(host, params)
        except Exception:                              # noqa: BLE001
            time.sleep(0.7 * (i + 1))
    if "commons.wikimedia.org" in host:
        # كومنز زعّجتنا مرة: مش هنستنى ٥٠ ثانية في كل لاعب، بنكمّل على Openverse.
        COMMONS_DOWN[0] = True
    raise RuntimeError("wikimedia api failed: %s" % host)


def slugify(name):
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()[:40]
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:6]
    return "%s-%s" % (s or "p", h)


def wanted():
    names = []
    f = DATA / "players" / "formations.json"
    if f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
        for L in d.get("leagues") or []:
            # الصفحة بتعرض تشكيلة الجولة الحالية لكل دوري (آخر نافذة كاملة) + تشكيلة الموسم،
            # فدي اللي محتاجة صور. تاريخ الجولات بيتخزن في البيانات ومش بيتعرض كملعب.
            ws = L.get("windows") or []
            if ws:
                names += [r["name"] for r in ws[-1].get("xi") or []]
            names += [r["name"] for r in (L.get("season") or {}).get("xi") or []]
    t = DATA / "players" / "team_of_week.json"
    if t.exists():
        names += [p["name"] for p in (json.loads(t.read_text(encoding="utf-8")).get("xi") or [])]
    a = DATA / "players" / "player_awards.json"
    if a.exists():
        try:
            d = json.loads(a.read_text(encoding="utf-8"))
            for L in d.get("leagues") or []:
                for tier in ("matchday", "month", "season"):
                    for e in (L.get(tier) or {}).get("history") or []:
                        if e.get("winner"):
                            names.append(e["winner"]["name"])
                    if (L.get(tier) or {}).get("winner"):
                        names.append(L[tier]["winner"]["name"])
        except Exception:                              # noqa: BLE001
            pass
    seen, out = set(), []
    for n in names:
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


tp.api = api_slow

OPENVERSE = "https://api.openverse.org/v1/images/"


def openverse_candidates(name):
    """مصدر تاني مرخّص: Openverse بتجمّع صور CC من فليكر وغيرها، وبترجّع الترخيص واسم صاحب الصورة.
    بنستخدمه لما كومنز يرد بالراحة أو يزعّجنا (429)، عشان الصفحة متطلعش بدواير فاضية."""
    import urllib.parse
    out = []
    q = urllib.parse.urlencode({"q": name, "license_type": "all-cc", "page_size": "12"})
    try:
        req = urllib.request.Request(OPENVERSE + "?" + q, headers={"User-Agent": tp.UA["User-Agent"]})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception:                                  # noqa: BLE001
        return out
    last = name.split()[-1].lower()
    for it in d.get("results") or []:
        title = (it.get("title") or "") + " " + (it.get("creator") or "")
        if last not in title.lower():
            continue
        url = it.get("url")
        if not url:
            continue
        out.append({"url": url, "license": it.get("license"), "artist": it.get("creator"),
                    "source": it.get("foreign_landing_url"), "file": it.get("title") or name,
                    "w": it.get("width"), "h": it.get("height"), "from": "openverse"})
    return out


def fetch_one(name):
    """بيجرّب مرشّحين كومنز بالترتيب ويرجّع أحسن صورة قصّها."""
    titles = []
    if not COMMONS_DOWN[0]:
        for t in tp.PREFERRED.get(name, []):
            if t not in titles:
                titles.append(t)
        for t in tp.page_image_titles(name):
            if t not in titles:
                titles.append(t)
        for t in tp.commons_candidates(name):
            if t not in titles:
                titles.append(t)
    best = None
    infos = []
    for title in titles[:6]:
        info = tp.file_info(title)
        if info:
            info["from"] = "commons"
            infos.append(info)
    # لو كومنز مجابش وش واضح، بندر على Openverse قبل ما نستسلم للدايرة.
    if not infos:
        infos = openverse_candidates(name)
    for info in infos:
        with LOCK:
            got = tp.try_candidate(info, name)
        if not got:
            continue
        sq, box, ratio, face_px = got
        score = face_px
        if best is None or score > best[0]:
            best = (score, sq, info, box)
        if face_px >= 160:
            break
    if best is None:
        for info in openverse_candidates(name):
            with LOCK:
                got = tp.try_candidate(info, name)
            if got:
                best = (got[3], got[0], info, got[1])
                break
    if best is None:
        return None
    score, sq, info, box = best
    FACES.mkdir(parents=True, exist_ok=True)
    path = FACES / (slugify(name) + ".jpg")
    img = sq.resize((SIZE, SIZE), tp.Image.LANCZOS)
    img.save(path, format="JPEG", quality=84, optimize=True)
    credit = " ".join(x for x in [info.get("artist") or "", info.get("license") or ""] if x).strip()
    src_name = "Openverse" if info.get("from") == "openverse" else "Wikimedia Commons"
    return {"src": "/faces/" + path.name, "credit": credit or src_name, "from": src_name,
            "license": info.get("license"), "author": info.get("artist"),
            "source": info.get("source"), "file": info.get("file"), "box": box}


def main():
    limit = None
    rebuild = "--rebuild" in sys.argv
    for a in sys.argv[1:]:
        if a.startswith("--limit="):
            limit = int(a.split("=", 1)[1])
    idx = {}
    if "--retry-misses" in sys.argv and OUT.exists():
        idx = {k: v for k, v in json.loads(OUT.read_text(encoding="utf-8")).items() if v}
    elif OUT.exists() and not rebuild:
        try:
            idx = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:                              # noqa: BLE001
            idx = {}
    if "--openverse" in sys.argv:
        COMMONS_DOWN[0] = True
    tp.MAX_CANDIDATES = 3
    names = wanted()
    if "--only-misses" in sys.argv:
        todo = [n for n in names if not idx.get(n)]
        if limit:
            todo = todo[:limit]
        print("retrying %d names that came back empty" % len(todo), flush=True)
    todo = [n for n in names if n not in idx] if "--only-misses" not in sys.argv else todo
    if limit:
        todo = todo[:limit]
    print("names=%d have=%d todo=%d" % (len(names), len(names) - len(todo), len(todo)), flush=True)

    def work(n):
        try:
            return n, fetch_one(n)
        except Exception as e:                         # noqa: BLE001
            print("err", n, e, flush=True)
            return n, None

    done = 0

    def flush():
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(idx, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=5) as ex:
        for n, res in ex.map(work, todo):
            idx[n] = res
            done += 1
            # بنحفظ كل شوية: لو التشغيل اتقطع (كومنز بترد بالراحة أحيانًا) الشغل اللي خلص مبيضيعش.
            if done % 4 == 0:
                flush()
            if done % 20 == 0:
                print("  %d/%d" % (done, len(todo)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(idx, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    hit = sum(1 for v in idx.values() if v)
    print("faces=%d misses=%d total=%d" % (hit, len(idx) - hit, len(idx)))


if __name__ == "__main__":
    main()
