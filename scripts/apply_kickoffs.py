# -*- coding: utf-8 -*-
"""
scripts/apply_kickoffs.py — يحطّ موعد انطلاق كل ماتش كـ UTC حقيقي في data/record.json،
ويكتب التاريخ والساعة اللي هتتعرض للزائر بتوقيت القاهرة (Africa/Cairo).

data/kickoffs.json هو المصدر الموثّق (اتجاب من جداول ESPN وحقّقنا عليه من BBC).
لو ماتش مش متأكد منه، بنسيبه زي ما هو وبنعلّمه verified=false عشان الصفحة تقول إن الوقت مش متأكد.

التشغيل:  python scripts/apply_kickoffs.py
"""
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

try:
    from zoneinfo import ZoneInfo
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:  # noqa: BLE001
    CAIRO = timezone(__import__("datetime").timedelta(hours=2))

rec = json.loads((DATA / "record.json").read_text(encoding="utf-8"))
kick = json.loads((DATA / "kickoffs.json").read_text(encoding="utf-8"))

index = {(f["date"], f["home"], f["away"]): f for f in kick["fixtures"]}

changed, unverified = 0, []
for e in rec["entries"]:
    f = index.get((e["date"], e["home"], e["away"]))
    if not f:
        e["verified"] = False
        unverified.append((e["date"], e["home"], e["away"]))
        continue
    if not f.get("verified"):
        e["kickoff_utc"] = None
        e["verified"] = False
        unverified.append((e["date"], e["home"], e["away"]))
        continue
    utc = datetime.strptime(f["kickoff_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    loc = utc.astimezone(CAIRO)
    e["kickoff_utc"] = f["kickoff_utc"]
    e["verified"] = True
    new_date, new_time = loc.date().isoformat(), loc.strftime("%H:%M")
    if (e["date"], e["time"]) != (new_date, new_time):
        changed += 1
    e["date"], e["time"] = new_date, new_time

(DATA / "record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
print("entries:", len(rec["entries"]), "date/time changed:", changed, "unverified:", len(unverified))
for u in unverified:
    print("  unverified:", u)
