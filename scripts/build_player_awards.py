# -*- coding: utf-8 -*-
"""الجوايز: أحسن لاعب في الجولة، في الشهر، وفي الموسم - لكل دوري من الخمسة الكبار.

Measure, one line, printed on the page (same measure for all three tiers):
    نقطة لكل ماتش بدأ فيه + ٠.٥ لو دخل بديل + ٢ لكل هدف + ١.٥ لكل صناعة + نقطة للفوز + ٠.٥ للتعادل
    + ٢ للشبكة النظيفة للمدافع والحارس اللي بدأ + ٠.١ لكل تصدية للحارس

Threshold: he has to have started at least half of his club's matches in the window (a round, a month, the
season so far). Matchdays are date windows, never numbered rounds - ESPN publishes no round numbers and La
Liga's schedule cannot be reconstructed into rounds.

Usage: python scripts/build_player_awards.py [--no-fetch]
Writes data/players/player_awards.json
"""
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import season_data as sd  # noqa: E402

OUT = os.path.join(sd.ROOT, "data", "players", "player_awards.json")
MEASURE = ("نقطة لكل ماتش بدأ فيه، ونص نقطة لو دخل بديل، ونقطتين لكل هدف، ونقطة ونص لكل صناعة، "
           "ونقطة لفوز الفريق، ونص نقطة للتعادل، ونقطتين للشبكة النظيفة للمدافع والحارس، "
           "وعُشر نقطة لكل تصدية للحارس")
CONDITION = "شرط الاختيار: بدأ نص ماتشات فريقه في الفترة على الأقل"
NOTE = ("ده اختيارنا إحنا من أرقام الماتشات، مش جائزة رسمية من الدوري، ومش تقييم الموسم اللي في صفحة اللاعب")
MN = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def pick(rows, n=3):
    return [{"name": r["name"], "team": r["team"], "group": r["group"], "points": r["points"],
             "starts": r["starts"], "goals": r["goals"], "assists": r["assists"],
             "saves": r["saves"], "clean_sheets": r["clean_sheets"], "wins": r["wins"]} for r in rows[:n]]


def main():
    if "--no-fetch" not in sys.argv:
        sd.fetch()
    cache = sd.load()
    today = datetime.utcnow()
    cur_month = "%04d-%02d" % (today.year, today.month)
    leagues = []
    for slug, comp, ar in sd.LEAGUES:
        ms = sd.league_matches(cache, slug)
        if not ms:
            continue
        wins = sd.windows(slug, ms)
        md_hist = []
        for w in wins:
            if not w["complete"]:
                continue
            rows = sd.aggregate(w["matches"])
            if not rows:
                continue
            md_hist.append({"from": w["from"], "to": w["to"], "matches": len(w["matches"]),
                            "winner": pick(rows, 1)[0], "top": pick(rows, 3)})
        # months: every completed month of the season, latest first
        by_month = {}
        for m in ms:
            by_month.setdefault(m["date"][:7], []).append(m)
        month_hist = []
        for ym in sorted(by_month, reverse=True):
            if ym >= cur_month:
                continue
            rows = sd.aggregate(by_month[ym])
            if not rows:
                continue
            y, mo = ym.split("-")
            month_hist.append({"month": ym, "label": MN[int(mo) - 1] + " " + y, "matches": len(by_month[ym]),
                               "winner": pick(rows, 1)[0], "top": pick(rows, 3)})
        season_rows = sd.aggregate(ms)
        leagues.append({
            "slug": slug, "name_ar": ar,
            "matchday": {"history": list(reversed(md_hist)), "latest": md_hist[-1] if md_hist else None},
            "month": {"history": month_hist, "latest": month_hist[0] if month_hist else None},
            "season": {"from": ms[0]["date"], "to": ms[-1]["date"], "matches": len(ms),
                       "latest": {"from": ms[0]["date"], "to": ms[-1]["date"],
                                  "winner": pick(season_rows, 1)[0] if season_rows else None,
                                  "top": pick(season_rows, 3)}},
        })
        md = md_hist[-1]["winner"] if md_hist else None
        mo = month_hist[0]["winner"] if month_hist else None
        se = season_rows[0] if season_rows else None
        print("%-6s md %-22s %-18s %5.1f | month %-22s %5.1f | season %-22s %5.1f" % (
            slug, (md or {}).get("name", "-"), (md or {}).get("team", "-"), (md or {}).get("points", 0),
            (mo or {}).get("name", "-"), (mo or {}).get("points", 0),
            (se or {}).get("name", "-"), (se or {}).get("points", 0)))
    data = {"generated_at": today.strftime("%Y-%m-%dT%H:%M:%SZ"), "measure": MEASURE,
            "condition": CONDITION, "note": NOTE, "leagues": leagues}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote", OUT, os.path.getsize(OUT) // 1024, "KB")


if __name__ == "__main__":
    main()
