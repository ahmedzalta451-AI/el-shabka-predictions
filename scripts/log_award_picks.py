#!/usr/bin/env python3
"""log_award_picks.py — بيسجّل توقعات صاحب الكرة الذهبية 2027-2031 في السجل، بكل سنة وقاعدة حسمها.

2027 مسجّل قبل كده (awards|ballon-dor-2027-pick) وما بيتكتبش تاني — السجل append-only.
الباقي (2028-2031) بيتسجّل من data/players/picks_2027_2031.json، والفشل في أي سنة بيوقف السكربت
عشان ما يتسجلش نص التوقعات.
"""
import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import record_ledger as R  # noqa: E402

SRC = os.path.join(ROOT, "data", "players", "picks_2027_2031.json")
ALREADY = {2027}


def main():
    d = json.load(open(SRC, encoding="utf-8"))
    today = date.today().isoformat()
    wrote = []
    for y in d["years"]:
        year = y["year"]
        if year in ALREADY:
            continue
        p = y["pick"]
        claims = {
            "year": year,
            "pick": {"player": p["player"], "team": p["team"], "league": p["league"],
                     "goals": p["goals"], "assists": p["assists"], "mins": p["mins"],
                     "rating_now": p["rating"], "projected": p["projected"], "age_at": p["age_at"]},
            "top3": [{"player": t["player"], "team": t["team"], "projected": t["projected"]} for t in y["top3"]],
            "confidence": y["confidence"],
            "rests_on": y["rests_on"],
        }
        entry, new = R.publish(
            "awards",
            "صاحب الكرة الذهبية %d — توقعنا" % year,
            "ballon-dor-pick-%d" % year,
            today,
            claims,
            "بنقارن الاسم الأول عندنا بالفايز اللي اتعلن بعد الجايزة، وبنسجّل كمان إذا كان الفايز في أول 3 أو أول 5 عندنا.",
            "بعد إعلان جايزة %d" % year,
            {"source": "data/players/picks_2027_2031.json", "generated_at": d.get("generated_at")},
        )
        wrote.append((year, new, entry["id"]))
    for y, new, i in wrote:
        print(("logged " if new else "already ") + "%d %s" % (y, i))
    if not wrote:
        print("nothing to log")


if __name__ == "__main__":
    main()
