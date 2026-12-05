"""وشوش من واجهة FotMob العامة: بحث بالاسم بيرجّع المعرّف والنادي، والصورة 192×192.

الصورة بتتقبل لو الاسم مطابق بالحرف والنادي بيشترك في كلمة، أو لو الاسم مطابق
ومفيش غير مرشح واحد بالاسم ده (ساعتها بنسجّل إن النادي مختلف).
"""
import json
import os
import sys
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACES = os.path.join(ROOT, "data", "players", "faces.json")
CACHE = os.path.join(ROOT, "data", "players", "fotmob_cache.json")
OUTDIR = os.path.join(ROOT, "api", "static", "faces")
UA = {"User-Agent": "Mozilla/5.0"}


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(s.split())


def club_tokens(s):
    stop = {"afc", "as", "fc", "cf", "sc", "ac", "club", "de", "city", "united", "utd", "real", "athletic"}
    return {w for w in norm(s).split() if w not in stop}


def get(url, timeout=20):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def one(pl):
    name, club = pl["name"], pl["club"]
    try:
        d = json.loads(get("https://apigw.fotmob.com/searchapi/suggest?term=%s&lang=en" % urllib.parse.quote(name)))
    except Exception as exc:
        return {"name": name, "status": "suggest_fail", "error": str(exc)}
    opts = []
    for grp in d.get("squadMemberSuggest", []):
        opts += grp.get("options", [])
    exact = [o for o in opts if norm(o.get("text", "").split("|")[0]) == norm(name)]
    if not exact:
        return {"name": name, "status": "no_name"}
    best, score = None, -1
    for o in exact:
        tm = (o.get("payload") or {}).get("teamName", "")
        sc = len(club_tokens(club) & club_tokens(tm))
        if sc > score:
            best, score = o, sc
    payload = best.get("payload") or {}
    pid, team = payload.get("id"), payload.get("teamName", "")
    if score < 1 and len(exact) > 1:
        return {"name": name, "status": "club_mismatch_multi", "team": team, "id": pid}
    url = "https://images.fotmob.com/image_resources/playerimages/%s.png" % pid
    try:
        b = get(url)
    except Exception as exc:
        return {"name": name, "status": "image_fail", "id": pid, "error": str(exc)}
    path = os.path.join(OUTDIR, "fm-%s.png" % pid)
    open(path, "wb").write(b)
    return {"name": name, "status": "club_match" if score >= 1 else "name_only", "id": pid,
            "team": team, "file": "fm-%s.png" % pid, "bytes": len(b)}


def main():
    players = json.load(open(os.path.join(ROOT, "data", "transfer.json"), encoding="utf-8"))["players"]
    faces = json.load(open(FACES, encoding="utf-8"))
    cache = {}
    if os.path.exists(CACHE):
        cache = json.load(open(CACHE, encoding="utf-8"))
    todo = [{"name": p["name"], "club": p["club"]} for p in players if p["name"] not in cache]
    with ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(one, todo):
            cache[r["name"]] = r
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    counts = {}
    for p in players:
        r = cache.get(p["name"], {})
        counts[r.get("status", "missing")] = counts.get(r.get("status", "missing"), 0) + 1
        if r.get("status") in ("club_match", "name_only"):
            faces[p["name"]] = {
                "src": "/faces/" + r["file"],
                "from": "fotmob",
                "source": "https://www.fotmob.com/players/%s" % r["id"],
                "credit": "https://www.fotmob.com/players/%s" % r["id"],
                "license": "FotMob",
                "author": "FotMob",
                "size": [192, 192],
                "face_px": 192,
                "team_on_source": r.get("team", ""),
                "club_mismatch": r.get("status") == "name_only",
            }
    json.dump(faces, open(FACES, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("players", len(players), counts, "faces now", len(faces))
    bad = [n for n, r in cache.items() if r.get("status") == "club_mismatch_multi"]
    print("multi-candidate club mismatch", len(bad), bad[:10])


if __name__ == "__main__":
    main()
