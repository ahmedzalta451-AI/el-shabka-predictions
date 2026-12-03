# -*- coding: utf-8 -*-
"""
scripts/build_site_data.py — بيبني بيانات الصفحات الجديدة من football-data.co.uk
  data/form.json      آخر 5 نتائج حقيقية لكل فريق (W/D/L + السكور)
  data/xg_cards.json  آخر ماتشات الدوريات اللي فيها xG حقيقي: المتوقع vs اللي حصل
  data/record.json    سجل التوقعات: بيحسم الماتشات اللي خلصت (مش بيغيّر أي توقع اتسجل)
التشغيل:  python scripts/build_site_data.py
"""
import csv, io, json, sys, urllib.request
from datetime import datetime, date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
LEAGUES = ["E0", "SP1", "D1", "I1", "F1", "N1", "P1", "T1", "G1", "E1"]
XG_LEAGUES = {"E0", "SP1", "D1", "I1", "F1"}
SEASONS = ["2526", "2627"]


def fetch(season, lg):
    url = f"https://football-data.co.uk/mmz4281/{season}/{lg}.csv"
    try:
        raw = urllib.request.urlopen(url, timeout=30).read().decode("utf-8-sig", "replace")
    except Exception as e:  # noqa: BLE001
        print("skip", url, e); return []
    return list(csv.DictReader(io.StringIO(raw)))


def num(x):
    try: return float(x)
    except (TypeError, ValueError): return None


matches = []
for lg in LEAGUES:
    for s in SEASONS:
        for r in fetch(s, lg):
            if not r.get("FTR") or not r.get("HomeTeam"): continue
            try: d = datetime.strptime(r["Date"], "%d/%m/%Y").date()
            except ValueError:
                try: d = datetime.strptime(r["Date"], "%d/%m/%y").date()
                except ValueError: continue
            matches.append({"d": d, "lg": lg, "h": r["HomeTeam"], "a": r["AwayTeam"],
                            "hg": int(r["FTHG"]), "ag": int(r["FTAG"]), "res": r["FTR"],
                            "hxg": num(r.get("HxG")), "axg": num(r.get("AxG"))})
matches.sort(key=lambda m: m["d"])
latest = max(m["d"] for m in matches)

# ---------- الفورم ----------
by_team = {}
for m in matches:
    by_team.setdefault(m["h"], []).append((m, True))
    by_team.setdefault(m["a"], []).append((m, False))
form = {}
for t, lst in by_team.items():
    last = lst[-5:]
    if (latest - last[-1][0]["d"]).days > 45 or len(last) < 3: continue
    out = []
    for m, home in last:
        gf, ga = (m["hg"], m["ag"]) if home else (m["ag"], m["hg"])
        r = "W" if gf > ga else ("L" if gf < ga else "D")
        out.append({"r": r, "gf": gf, "ga": ga, "opp": m["a"] if home else m["h"],
                    "home": home, "date": m["d"].isoformat()})
    form[t] = out
(DATA / "form.json").write_text(json.dumps({"updated": latest.isoformat(), "teams": form},
                                           ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# ---------- كروت المتوقع vs الفعلي (xG حقيقي) ----------
xg = [m for m in matches if m["lg"] in XG_LEAGUES and m["hxg"] is not None and m["axg"] is not None]
cards = [{"date": m["d"].isoformat(), "lg": m["lg"], "home": m["h"], "away": m["a"],
          "hg": m["hg"], "ag": m["ag"], "hxg": m["hxg"], "axg": m["axg"]} for m in xg[-40:]][::-1]
(DATA / "xg_cards.json").write_text(json.dumps({"updated": latest.isoformat(), "cards": cards},
                                               ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# ---------- سجل التوقعات: حسم الماتشات اللي خلصت ----------
rec_path = DATA / "record.json"
rec = json.loads(rec_path.read_text(encoding="utf-8"))
idx = {(m["d"].isoformat(), m["h"], m["a"]): m for m in matches}
settled = 0
for e in rec["entries"]:
    if e.get("result"): continue
    m = idx.get((e["date"], e["home"], e["away"]))
    if m:
        e["result"] = {"hg": m["hg"], "ag": m["ag"], "res": m["res"]}
        e["hit"] = (m["res"] == e["pick"])
        settled += 1
rec["updated"] = date.today().isoformat()
rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"form teams={len(form)} cards={len(cards)} latest={latest} settled_now={settled}")
