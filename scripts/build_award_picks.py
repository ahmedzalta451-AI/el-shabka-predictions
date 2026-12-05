#!/usr/bin/env python3
"""build_award_picks.py — توقعات صاحب الكرة الذهبية لخمس سنين قدام (2027-2031)، كلها محسوبة من البيانات.

الطبقات:
1. الموسم الجاري (2026/27): تقييم من أرقام FBref — أهداف/90 و0.40 + صناعة/90 و0.20 + وزن الدقايق، فوق 900 دقيقة.
2. العمر: من لقطة Transfermarkt المحلية (تاريخ الميلاد). اللقطة خاصة ومش بتتنشر ولا بتتكمّت.
3. المسار: ميل تقييم اللاعب في فهرستنا (2015-2026) بيتقلّص للنص وبسقف ±5 نقطة في السنة.
4. منحنى العمر: مش مفترض من برّه — بيتقاس من نفس الفهرست (وسيط تغيّر التقييم لكل سنة عمر)،
   لأن الفهرست فيه تقييم كل موسم، وتاريخ الميلاد بيوصلنا العمر.

كل سنة ليها ثقة مختلفة، والثقة بتتكتب في الملف (مش على الصفحة) عشان أي حد يقرا الملف يعرف كل سنة واقفة على إيه.
"""
import json
import os
import statistics
from datetime import date

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.expanduser("~/pd/fb_2026_27_raw.json")
TM = os.path.expanduser("~/pd/tm.duckdb")
INDEX = os.path.join(ROOT, "data", "players", "index.json")
OUT = os.path.join(ROOT, "data", "players", "picks_2027_2031.json")
YEARS = [2027, 2028, 2029, 2030, 2031]
W = dict(goals=0.40, assists=0.20, minutes=0.15)
MIN_MIN = 900
SLOPE_SHRINK = 0.5
SLOPE_CAP = 5.0
SLOPE_DECAY = 0.6
MEAN_PULL = 0.12
MEAN_RATING = 22.0
SEASON_END = date(2027, 1, 1)          # العمر بيتحسب في وسط موسم 2026/27


def num(s):
    try:
        return float(str(s).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def norm(s):
    s = (s or "").lower().replace("é", "e").replace("è", "e").replace("ë", "e").replace("á", "a")
    s = s.replace("à", "a").replace("í", "i").replace("ó", "o").replace("ö", "o").replace("ü", "u")
    s = s.replace("ä", "a").replace("ç", "c").replace("ñ", "n").replace("ø", "o").replace("'", "").replace("-", " ")
    return " ".join(s.split())


def load_ages():
    c = duckdb.connect(TM, read_only=True)
    rows = c.execute("select name, date_of_birth from players where date_of_birth is not null").fetchall()
    c.close()
    out = {}
    for name, dob in rows:
        out.setdefault(norm(name), []).append(dob.date() if hasattr(dob, "date") else dob)
    return {k: v[0] for k, v in out.items() if len(v) == 1}


def load_index():
    d = json.load(open(INDEX, encoding="utf-8"))
    cols = d["cols"]
    by_pid, by_name = {}, {}
    for row in d["rows"]:
        r = dict(zip(cols, row))
        by_pid.setdefault(r["pid"], []).append(r)
        by_name.setdefault(norm(r["name"]), []).append(r)
    return by_pid, by_name


def age_curve(by_pid, ages_by_name):
    """وسيط تغيّر التقييم من موسم لموسم، لكل عمر. مقاس من الفهرست نفسه."""
    deltas = {}
    for pid, rows in by_pid.items():
        rows = sorted(rows, key=lambda r: r["season"])
        dob = None
        for nm in {r["name"] for r in rows}:
            if norm(nm) in ages_by_name:
                dob = ages_by_name[norm(nm)]
                break
        if not dob:
            continue
        for a, b in zip(rows, rows[1:]):
            if int(b["season"]) - int(a["season"]) != 1:
                continue
            season_start = date(int(a["season"]), 12, 31)
            age = season_start.year - dob.year
            deltas.setdefault(age, []).append(b["rating"] - a["rating"])
    curve = {ag: round(statistics.median(v), 2) for ag, v in deltas.items() if len(v) >= 20}
    return curve, {ag: len(v) for ag, v in deltas.items()}


def slope_for(by_pid, pid, seasons=4):
    rows = sorted([r for r in by_pid.get(pid, []) if int(r["season"]) >= 2022], key=lambda r: r["season"])
    if len(rows) < 3:
        return 0.0, len(rows)
    xs = [int(r["season"]) for r in rows]
    ys = [r["rating"] for r in rows]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if not den:
        return 0.0, len(rows)
    s = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    s *= SLOPE_SHRINK
    s = max(-SLOPE_CAP, min(SLOPE_CAP, s))
    return round(s, 2), len(rows)


def main():
    d = json.load(open(RAW, encoding="utf-8"))
    ages = load_ages()
    by_pid, by_name = load_index()
    curve, curve_n = age_curve(by_pid, ages)

    pool = []
    for league, ps in d["leagues"].items():
        for p in ps:
            mins = num(p.get("minutes"))
            if mins < MIN_MIN:
                continue
            g, a = num(p.get("goals")), num(p.get("assists"))
            rel = min(mins / 2000.0, 1.0)
            rating = round(100.0 * (W["goals"] * g * 90.0 / mins + W["assists"] * a * 90.0 / mins + W["minutes"] * rel) * rel / 0.75, 1)
            key = norm(p["player"])
            dob = ages.get(key)
            pid = None
            if key in by_name and len({r["pid"] for r in by_name[key]}) == 1:
                pid = by_name[key][0]["pid"]
            sl, n = slope_for(by_pid, pid) if pid else (0.0, 0)
            age = (SEASON_END - dob).days / 365.25 if dob else None
            pool.append(dict(player=p["player"], team=p["team"], league=league, pos=p.get("position") or "",
                             mins=int(mins), goals=int(g), assists=int(a), rating=rating,
                             age=None if age is None else round(age, 1), dob=dob.isoformat() if dob else None,
                             slope=sl, seasons=n, pid=pid))

    have_age = [p for p in pool if p["age"] is not None]
    print("pool=%d with_age=%d curve_buckets=%d" % (len(pool), len(have_age), len(curve)))

    years = []
    for i, yr in enumerate(YEARS):
        scored = []
        for p in have_age:
            r = p["rating"]
            age0 = p["age"]
            # 2027 is the current-season ranking itself, untouched: it is the entry already in the record.
            if i > 0:
                for k in range(1, i + 1):
                    age_k = int(age0 + k)
                    step = curve.get(age_k, curve.get(max(curve) if age_k > max(curve) else min(curve), 0.0)) if curve else 0.0
                    slope_k = p["slope"] * (SLOPE_DECAY ** (k - 1))
                    r = r + slope_k + step - MEAN_PULL * (r - MEAN_RATING)
            scored.append(dict(p, projected=round(r, 1), age_at=round(age0 + i, 1)))
        scored.sort(key=lambda x: -x["projected"])
        top = scored[:3]
        confidence = ["high", "medium", "low", "very low", "very low"][i]
        rests = {0: "current-season goals, assists and minutes, plus age and last-four-season trajectory",
                 1: "current season + trajectory + the measured age curve",
                 2: "trajectory and the age curve carry most of it; current season fades",
                 3: "almost entirely the age curve and trajectory; current form contributes little",
                 4: "age curve and trajectory only; this is a shape, not a forecast"}[i]
        years.append({"year": yr, "pick": top[0], "top3": top, "confidence": confidence, "rests_on": rests})

    out = {"generated_at": date.today().isoformat(),
           "season": "2026/27",
           "method": {"weights": W, "min_minutes": MIN_MIN, "slope_shrink": SLOPE_SHRINK, "slope_cap": SLOPE_CAP, "slope_decay": SLOPE_DECAY,
                      "mean_pull": MEAN_PULL, "mean_rating": MEAN_RATING,
                      "age_curve": curve, "age_curve_samples": curve_n,
                      "age_curve_source": "median season-to-season rating change per age, measured on data/players/index.json with birth dates from the local Transfermarkt snapshot"},
           "pool": len(have_age),
           "years": [{**y, "pick": {k: v for k, v in y["pick"].items() if k not in ("dob",)},
                      "top3": [{k: v for k, v in t.items() if k not in ("dob",)} for t in y["top3"]]} for y in years]}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for y in out["years"]:
        p = y["pick"]
        print("%d %-20s %-18s age %4.1f  now %5.1f -> %5.1f  g%d a%d min%d  [%s]" %
              (y["year"], p["player"], p["team"], p["age_at"], p["rating"], p["projected"], p["goals"], p["assists"], p["mins"], y["confidence"]))
    print("curve:", {k: curve[k] for k in sorted(curve)})


if __name__ == "__main__":
    main()
