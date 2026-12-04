# -*- coding: utf-8 -*-
"""scripts/build_h2h.py - بيبني data/h2h.json: كام مرة كل فريقين اتقابلوا في بيانات الدوريات (مواسم 2021/22 -> الحالي).
المصدر: football-data.co.uk. المفتاح "فريقA|فريقB" (أبجديا) والقيمة [فوز A, تعادل, فوز B, عدد, آخر تاريخ]."""
import csv, io, json, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SEASONS = ["2122", "2223", "2324", "2425", "2526", "2627"]
LEAGUES = ["E0", "SP1", "D1", "I1", "F1", "N1", "P1", "T1", "G1", "E1"]
out, n = {}, 0
for lg in LEAGUES:
    for s in SEASONS:
        try:
            raw = urllib.request.urlopen(f"https://football-data.co.uk/mmz4281/{s}/{lg}.csv", timeout=30).read().decode("utf-8-sig", "replace")
        except Exception as e:  # noqa: BLE001
            print("skip", lg, s, e); continue
        for r in csv.DictReader(io.StringIO(raw)):
            if not r.get("FTR") or not r.get("HomeTeam"): continue
            h, a = r["HomeTeam"], r["AwayTeam"]
            d, m, y = r["Date"].split("/"); y = int(y) + (2000 if int(y) < 100 else 0)
            date = f"{y:04d}-{int(m):02d}-{int(d):02d}"
            key = "|".join(sorted([h, a]))
            v = out.setdefault(key, [0, 0, 0, 0, ""])
            first = key.split("|")[0]
            if r["FTR"] == "D": v[1] += 1
            elif (r["FTR"] == "H") == (h == first): v[0] += 1
            else: v[2] += 1
            v[3] += 1; v[4] = max(v[4], date); n += 1
(ROOT / "data" / "h2h.json").write_text(json.dumps({"seasons": "2021/22-2026/27", "matches": n, "pairs": out},
                                                    ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print("matches", n, "pairs", len(out))
