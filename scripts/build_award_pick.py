#!/usr/bin/env python3
"""build_award_pick.py — توقع صاحب الكرة الذهبية للموسم الحالي من أرقام FBref.

الأساس (بيتقول على الصفحة في سطر): أهداف/90 (0.40) + صناعة/90 (0.20) + دقايق (0.15)،
على الدوريات الخمسة الكبرى، للموسم الجاري، ولاعب فوق 900 دقيقة.
مفيش بطولات ولا أوروبا ولا منتخبات — دي مش متاحة لينا للموسم الجاري، والكارت بيقول كده.
"""
import json, os, statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.expanduser("~/pd/fb_2026_27_raw.json")
OUT = os.path.join(ROOT, "data", "players", "pick_2027.json")
W = dict(goals=0.40, assists=0.20, minutes=0.15)
TOPM = sum(W.values())
MIN_MIN = 900


def num(s):
    try:
        return float(str(s).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def main():
    d = json.load(open(RAW, encoding="utf-8"))
    rows = []
    for league, ps in d["leagues"].items():
        for p in ps:
            mins = num(p.get("minutes"))
            if mins < MIN_MIN:
                continue
            rows.append(dict(player=p["player"], team=p["team"], league=league, pos=p.get("position") or "",
                             mins=int(mins), goals=int(num(p.get("goals"))), assists=int(num(p.get("assists"))),
                             g90=num(p.get("goals")) * 90.0 / mins, a90=num(p.get("assists")) * 90.0 / mins))
    for x in rows:
        rel = min(x["mins"] / 2000.0, 1.0)
        s0 = (W["goals"] * x["g90"] + W["assists"] * x["a90"] + W["minutes"] * rel) * rel
        x["rating"] = round(100.0 * s0 / 0.75, 1)
    rows.sort(key=lambda x: -x["rating"])
    top = rows[:10]
    out = {
        "season": "2026/27",
        "generated_from": "FBref league tables, 2026-27, big five, fetched one page at a time",
        "basis": "أهداف/90 0.40 + صناعة/90 0.20، مضروبين في وزن الدقايق (2000 دقيقة = وزن كامل)، فوق 900 دقيقة، والدوريات الخمسة.",
        "blind": "المعادلة دي مش شايفة أي عمل دفاعي ولا بطولات ولا أوروبا ولا منتخبات — البيانات دي مش متاحة للموسم الجاري.",
        "cutoff_minutes": MIN_MIN,
        "players_in_pool": len(rows),
        "top": [{"player": x["player"], "team": x["team"], "league": x["league"], "pos": x["pos"],
                 "mins": x["mins"], "goals": x["goals"], "assists": x["assists"], "rating": x["rating"]} for x in top],
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("pool:", len(rows))
    for i, x in enumerate(top[:5], 1):
        print(i, x["player"], x["team"], x["league"], x["pos"], "g", x["goals"], "a", x["assists"], "min", x["mins"], "rating", x["rating"])


if __name__ == "__main__":
    main()
