# -*- coding: utf-8 -*-
"""أحسن ١١: the best XI of each matchday and of the season, per big-five league.

Selection is the award measure in season_data.py (position-fair, so a defender or keeper can be picked), and
every XI carries the window it covers. Nothing here is an official team of the round.

Usage: python scripts/build_formations.py [--no-fetch]
Writes data/players/formations.json
"""
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import season_data as sd  # noqa: E402

OUT = os.path.join(sd.ROOT, "data", "players", "formations.json")


def slim(r):
    return {"name": r["name"], "team": r["team"], "group": r["group"], "slot": r.get("slot", r["group"]),
            "points": r["points"], "starts": r["starts"], "goals": r["goals"], "assists": r["assists"],
            "saves": r["saves"], "clean_sheets": r["clean_sheets"]}


def main():
    if "--no-fetch" not in sys.argv:
        sd.fetch()
    cache = sd.load()
    leagues = []
    for slug, comp, ar in sd.LEAGUES:
        ms = sd.league_matches(cache, slug)
        if not ms:
            continue
        wins = sd.windows(slug, ms)
        out = []
        last = next((w for w in reversed(wins) if w["complete"]), None)
        for w in wins:
            if not w["complete"] or w is not last:
                continue
            rows = sd.aggregate(w["matches"])
            xi, short = sd.best_xi(rows)
            if not xi:
                continue
            out.append({"from": w["from"], "to": w["to"], "matches": len(w["matches"]),
                        "xi": [slim(r) for r in xi], "short": short})
        # الصفحة بتعرض الجولة الحالية بس؛ تاريخ الجولات بيتحسب في بيانات الجوايز.
        season_rows = sd.aggregate(ms)
        sxi, sshort = sd.best_xi(season_rows)
        leagues.append({"slug": slug, "name_ar": ar,
                        "windows": out,
                        "season": {"from": ms[0]["date"], "to": ms[-1]["date"], "matches": len(ms),
                                   "xi": [slim(r) for r in sxi], "short": sshort}})
        print("%-6s windows=%2d season_xi=%2d short=%s" % (slug, len(out), len(sxi), sshort or "none"))
    data = {"generated_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "formation": sd.FORMATION, "leagues": leagues}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote", OUT, os.path.getsize(OUT) // 1024, "KB")
    for L in leagues:
        w = L["windows"][-1] if L["windows"] else None
        if not w:
            continue
        print("--", L["name_ar"], w["from"], w["to"])
        for r in w["xi"]:
            print("   %-3s %-24s %-20s %5.1f" % (r["slot"], r["name"][:24], r["team"][:20], r["points"]))


if __name__ == "__main__":
    main()
