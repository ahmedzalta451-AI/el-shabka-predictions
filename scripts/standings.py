"""جداول الترتيب: بتتجاب من مصادر حية (ESPN، وويكيبيديا للدوري المصري لأن ESPN مش مغطيه) وبتتراجع قبل ما تتنشر.
لو أي فحص فشل، الجدول ده مبيتنشرش: بنرجع آخر لقطة محفوظة ونعلّمها بوضوح، أو بنقول إنه مش متاح."""
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

# slug → بيانات المسابقة. covered: الموديل بيتوقع ماتشاتها (باقي المسابقات عرض فقط).
# الإضافة مسابقة جديدة = سطر هنا، مش تعديل في الكود.
COMPETITIONS = {
    "egyptian-premier-league": {"ar": "الدوري المصري", "group": "الدوري المصري", "covered": False,
                                "kind": "wikipedia", "ref": "2026–27 Egyptian Premier League", "expect": 20},
    "premier-league":   {"ar": "الدوري الإنجليزي", "group": "الدوريات الخمسة الكبرى", "covered": True,
                         "kind": "espn", "ref": "eng.1", "expect": 20},
    "la-liga":          {"ar": "الدوري الإسباني", "group": "الدوريات الخمسة الكبرى", "covered": True,
                         "kind": "espn", "ref": "esp.1", "expect": 20},
    "serie-a":          {"ar": "الدوري الإيطالي", "group": "الدوريات الخمسة الكبرى", "covered": False,
                         "kind": "espn", "ref": "ita.1", "expect": 20},
    "bundesliga":       {"ar": "الدوري الألماني", "group": "الدوريات الخمسة الكبرى", "covered": False,
                         "kind": "espn", "ref": "ger.1", "expect": 18},
    "ligue-1":          {"ar": "الدوري الفرنسي", "group": "الدوريات الخمسة الكبرى", "covered": False,
                         "kind": "espn", "ref": "fra.1", "expect": 18},
    "champions-league": {"ar": "دوري أبطال أوروبا", "group": "أوروبا", "covered": True,
                         "kind": "espn", "ref": "uefa.champions", "expect": 36},
}
GROUP_ORDER = ["الدوري المصري", "الدوريات الخمسة الكبرى", "أوروبا"]
ESPN_URL = "https://site.api.espn.com/apis/v2/sports/soccer/%s/standings"
WIKI_URL = "https://en.wikipedia.org/wiki/%s"
UA = "el-shabka-standings/1.0"
_cache = {}


def _get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")


def _validate(rows, expect_n):
    """فحوص مشتركة لأي جدول قبل النشر. بترجع نص الغلط أو None."""
    if len(rows) != expect_n:
        return "عدد الفرق %d مش %d" % (len(rows), expect_n)
    for r in rows:
        if r["w"] + r["d"] + r["l"] != r["gp"]:
            return "ف/ت/خ مش بتجمع على الماتشات: " + r["team"]
        if r["gf"] - r["ga"] != r["gd"]:
            return "فرق الأهداف غلط: " + r["team"]
        if 3 * r["w"] + r["d"] - r["ded"] != r["pts"]:
            return "النقاط مش بتطلع من الفوز والتعادل (ممكن خصم نقاط مش معلن): " + r["team"]
    if [r["rank"] for r in rows] != list(range(1, expect_n + 1)):
        return "الترتيب مش 1..%d" % expect_n
    # النقاط لازم تكون غير متزايدة. منقارنش فارق الأهداف: دوريات زي الإسباني والإيطالي بتحسم بالمواجهات المباشرة.
    for a, b in zip(rows, rows[1:]):
        if a["pts"] < b["pts"]:
            return "الترتيب مش متسق مع النقاط: %s قبل %s" % (a["team"], b["team"])
    gps = [r["gp"] for r in rows]
    if max(gps) - min(gps) > 3 or max(gps) == 0:
        return "عدد الماتشات متباعد جدًا (%d-%d)" % (min(gps), max(gps))
    return None


def parse_espn(j, expect_n):
    """بيرجّع (rows, season, error). error != None يعني الجدول مرفوض."""
    ch = j.get("children") or []
    if len(ch) != 1:
        return None, None, "شكل الرد مش متوقع (%d مجموعة)" % len(ch)
    st = ch[0].get("standings") or {}
    entries = st.get("entries") or []
    rows = []
    try:
        for e in entries:
            s = {x["name"]: x.get("value") for x in e.get("stats", [])}
            rows.append(dict(team=e["team"]["displayName"], rank=int(s["rank"]), gp=int(s["gamesPlayed"]),
                             w=int(s["wins"]), d=int(s["ties"]), l=int(s["losses"]), gf=int(s["pointsFor"]),
                             ga=int(s["pointsAgainst"]), gd=int(s["pointDifferential"]), pts=int(s["points"]),
                             ded=int(s.get("deductions") or 0)))
    except (KeyError, TypeError, ValueError):
        return None, None, "صف ناقص أو غير مقروء"
    rows.sort(key=lambda r: r["rank"])
    err = _validate(rows, expect_n)
    if err:
        return None, None, err
    season = st.get("seasonDisplayName") or ch[0].get("name") or ""
    sy = (j.get("seasons") or [{}])[0].get("seasonYears") or ""
    return rows, (sy or season), None


class _WikiTables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.cur = self.row = self.cell = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and "wikitable" in (a.get("class") or ""):
            self.cur = []
        elif self.cur is not None and tag == "tr":
            self.row = []
        elif self.row is not None and tag in ("td", "th"):
            self.cell = ""

    def handle_endtag(self, tag):
        if tag == "table" and self.cur is not None:
            self.tables.append(self.cur)
            self.cur = None
        elif tag == "tr" and self.row is not None:
            if self.cur is not None and self.row:
                self.cur.append(self.row)
            self.row = None
        elif tag in ("td", "th") and self.cell is not None:
            if self.row is not None:
                self.row.append(re.sub(r"\s+", " ", self.cell).strip())
            self.cell = None

    def handle_data(self, d):
        if self.cell is not None:
            self.cell += d


def parse_wikipedia(html, expect_n):
    """جدول الدوري من صفحة ويكيبيديا: بندور على الجدول اللي هيدره Pos/Team/Pld. نفس فحوص ESPN."""
    p = _WikiTables()
    p.feed(html)
    table = None
    for t in p.tables:
        hdr = [re.sub(r"\[.*?\]", "", c).strip() for c in (t[0] if t else [])]
        if hdr[:3] == ["Pos", "Team", "Pld"] and "Pts" in hdr:
            table = (hdr, t[1:])
            break
    if not table:
        return None, None, "ملقيناش جدول الدوري في الصفحة"
    hdr, body = table
    idx = {k: hdr.index(k) for k in ("Pos", "Team", "Pld", "W", "D", "L", "GF", "GA", "GD", "Pts")}
    rows = []
    try:
        for r in body:
            if len(r) <= idx["Pts"] or not r[idx["Pos"]].strip().isdigit():
                continue
            team = re.sub(r"\s*\((?:C|R|Q|O|P|X)\)\s*$", "", r[idx["Team"]]).strip()
            rows.append(dict(team=team, rank=int(r[idx["Pos"]]), gp=int(r[idx["Pld"]]),
                             w=int(r[idx["W"]]), d=int(r[idx["D"]]), l=int(r[idx["L"]]),
                             gf=int(r[idx["GF"]]), ga=int(r[idx["GA"]]),
                             gd=int(r[idx["GD"]].replace("−", "-").replace("+", "")),
                             pts=int(r[idx["Pts"]]), ded=0))
    except (KeyError, TypeError, ValueError):
        return None, None, "صف ناقص أو غير مقروء"
    rows.sort(key=lambda r: r["rank"])
    err = _validate(rows, expect_n)
    if err:
        return None, None, err
    return rows, "", None


def fetch_all(slugs=None):
    """بيرجّع (tables, errors). كل جدول: dict فيه rows وseason وfetched_at (UTC ISO) والمصدر."""
    out, errs = {}, {}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for slug, c in COMPETITIONS.items():
        if slugs and slug not in slugs:
            continue
        try:
            if c["kind"] == "espn":
                rows, season, err = parse_espn(json.loads(_get(ESPN_URL % c["ref"])), c["expect"])
                src = "ESPN"
            else:
                rows, season, err = parse_wikipedia(_get(WIKI_URL % urllib.parse.quote(c["ref"].replace(" ", "_"))), c["expect"])
                season = season or c["ref"].split(" ")[0]
                src = "Wikipedia"
        except Exception as exc:  # noqa: BLE001
            rows, season, err, src = None, None, "فشل الجلب: " + str(exc)[:120], c["kind"]
        if err:
            errs[slug] = err
        else:
            out[slug] = {"name_ar": c["ar"], "season": season, "fetched_at": now, "source": src, "rows": rows}
    return out, errs


def same_rows(a, b):
    return [(r["team"], r["gp"], r["pts"], r["gd"], r["gf"], r["rank"]) for r in (a or {}).get("rows", [])] == \
           [(r["team"], r["gp"], r["pts"], r["gd"], r["gf"], r["rank"]) for r in (b or {}).get("rows", [])]


def live(snapshot, ttl=300):
    """جداول حية (كاش 5 دقايق في الذاكرة). أي جدول فشل أو اترفض بنرجع بداله اللقطة المحفوظة ونقول ده."""
    now = time.time()
    if _cache.get("t", 0) + ttl > now and _cache.get("v") is not None:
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
