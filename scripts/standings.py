"""جداول الترتيب: بتتجاب من ESPN (مصدر حي) وبتتراجع قبل ما تتنشر. لو أي فحص فشل، الجدول ده مبيتنشرش."""
import json
import time
import urllib.request
from datetime import datetime, timezone

# slug ← (اسم عربي زي ما هو في السجل، كود ESPN، عدد الفرق المتوقع)
COMPETITIONS = {
    "premier-league": ("الدوري الإنجليزي", "eng.1", 20),
    "la-liga": ("الدوري الإسباني", "esp.1", 20),
    "champions-league": ("دوري أبطال أوروبا", "uefa.champions", 36),
}
URL = "https://site.api.espn.com/apis/v2/sports/soccer/%s/standings"
_cache = {}


def _fetch(code, timeout=8):
    req = urllib.request.Request(URL % code, headers={"User-Agent": "el-shabka-standings"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def parse(j, expect_n):
    """بيرجّع (rows, season, error). error != None يعني الجدول مرفوض."""
    ch = j.get("children") or []
    if len(ch) != 1:
        return None, None, "شكل الرد مش متوقع (%d مجموعة)" % len(ch)
    st = ch[0].get("standings") or {}
    entries = st.get("entries") or []
    if len(entries) != expect_n:
        return None, None, "عدد الفرق %d مش %d" % (len(entries), expect_n)
    rows = []
    for e in entries:
        s = {x["name"]: x.get("value") for x in e.get("stats", [])}
        try:
            r = dict(team=e["team"]["displayName"], rank=int(s["rank"]), gp=int(s["gamesPlayed"]), w=int(s["wins"]),
                     d=int(s["ties"]), l=int(s["losses"]), gf=int(s["pointsFor"]), ga=int(s["pointsAgainst"]),
                     gd=int(s["pointDifferential"]), pts=int(s["points"]), ded=int(s.get("deductions") or 0))
        except (KeyError, TypeError, ValueError):
            return None, None, "صف ناقص: " + str(e.get("team", {}).get("displayName"))
        if r["w"] + r["d"] + r["l"] != r["gp"]:
            return None, None, "ف/ت/خ مش بتجمع على الماتشات: " + r["team"]
        if r["gf"] - r["ga"] != r["gd"]:
            return None, None, "فرق الأهداف غلط: " + r["team"]
        if 3 * r["w"] + r["d"] - r["ded"] != r["pts"]:
            return None, None, "النقاط مش بتطلع من الفوز والتعادل: " + r["team"]
        rows.append(r)
    rows.sort(key=lambda r: r["rank"])
    if [r["rank"] for r in rows] != list(range(1, expect_n + 1)):
        return None, None, "الترتيب مش 1..%d" % expect_n
    for a, b in zip(rows, rows[1:]):
        if (a["pts"], a["gd"], a["gf"]) < (b["pts"], b["gd"], b["gf"]):
            return None, None, "الترتيب مش متسق مع النقاط: %s قبل %s" % (a["team"], b["team"])
    # كل الفرق في الدوري لعبت عدد قريب من الماتشات، غير كده يبقى فيه حاجة ناقصة
    gps = [r["gp"] for r in rows]
    if max(gps) - min(gps) > 3 or max(gps) == 0:
        return None, None, "عدد الماتشات متباعد جدًا (%d-%d)" % (min(gps), max(gps))
    season = (ch[0].get("standings") or {}).get("seasonDisplayName") or ch[0].get("name") or ""
    sy = (j.get("seasons") or [{}])[0].get("seasonYears") or (ch[0].get("abbreviation") if "-" in str(ch[0].get("abbreviation", "")) else "")
    return rows, (sy or season), None


def fetch_all(slugs=None):
    """بيرجّع (tables, errors). كل جدول: dict فيه rows وseason وfetched_at (UTC ISO)."""
    out, errs = {}, {}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for slug, (ar, code, n) in COMPETITIONS.items():
        if slugs and slug not in slugs:
            continue
        try:
            rows, season, err = parse(_fetch(code), n)
        except Exception as exc:  # noqa: BLE001
            rows, season, err = None, None, "فشل الجلب: " + str(exc)[:120]
        if err:
            errs[slug] = err
        else:
            out[slug] = {"name_ar": ar, "season": season, "fetched_at": now, "source": "ESPN", "rows": rows}
    return out, errs


def same_rows(a, b):
    return [(r["team"], r["gp"], r["pts"], r["gd"], r["gf"], r["rank"]) for r in (a or {}).get("rows", [])] == \
           [(r["team"], r["gp"], r["pts"], r["gd"], r["gf"], r["rank"]) for r in (b or {}).get("rows", [])]


def live(snapshot, ttl=300):
    """جداول حية (كاش 5 دقايق في الذاكرة). أي جدول فشل أو اترفض بنرجع بداله اللقطة المحفوظة ونقول ده."""
    now = time.time()
    if _cache.get("t", 0) + ttl > now and _cache.get("v"):
        return _cache["v"]
    got, errs = fetch_all()
    res = {}
    for slug in COMPETITIONS:
        if slug in got:
            res[slug] = dict(got[slug], from_snapshot=False)
        elif snapshot and slug in snapshot:
            res[slug] = dict(snapshot[slug], from_snapshot=True, live_error=errs.get(slug))
    _cache.update(t=now, v=res)
    return res
