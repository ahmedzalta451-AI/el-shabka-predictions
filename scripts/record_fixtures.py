# -*- coding: utf-8 -*-
"""scripts/record_fixtures.py — بيسجّل توقعات الماتشات الجاية من فيد football-data.co.uk.

القواعد:
- append-only: مبيلمسش أي إدخال موجود (المفتاح: التاريخ + الفريقين).
- بيسجّل بس الماتشات اللي لسه مبدأتش، وبس الدوريات اللي الموديل بيغطيها فعلاً.
- أي فريق مش معروف للموديل بيتخطّى ويتعدّ في التقرير، مش بيتخمّن.
- الأرقام كلها من predictor مباشرة (v2-global لو الماتش بين دوريتين).

التشغيل:
  python scripts/record_fixtures.py            # dry run
  python scripts/record_fixtures.py --write    # يكتب في data/record.json
"""
import csv, io, json, sys, urllib.request, collections
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import common  # noqa: E402
import predictor as predictor_mod  # noqa: E402

DATA = ROOT / "data"
# نفس الأسماء القصيرة اللي السجل مستخدمها للدوريين دول من الأول.
NAME_OVERRIDE = {"E0": "الدوري الإنجليزي", "SP1": "الدوري الإسباني"}
FEED = "https://www.football-data.co.uk/fixtures.csv"
DAYS = 10


def fetch_rows():
    raw = urllib.request.urlopen(FEED, timeout=30).read().decode("utf-8-sig", "replace")
    return list(csv.DictReader(io.StringIO(raw)))


def kickoff(row):
    try:
        d = datetime.strptime(row["Date"], "%d/%m/%Y")
    except (KeyError, ValueError):
        return None
    t = (row.get("Time") or "").strip()
    try:
        hh, mm = [int(x) for x in t.split(":")[:2]]
    except ValueError:
        hh, mm = 15, 0
    return d.replace(hour=hh, minute=mm, tzinfo=timezone.utc)


def main():
    write = "--write" in sys.argv
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=DAYS)
    P = predictor_mod.Predictor()
    rec_path = DATA / "record.json"
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    entries = rec.get("entries") or []
    seen = {(e.get("date"), e.get("home"), e.get("away")) for e in entries}

    added, skipped_unknown, skipped_started, skipped_league, per_comp = [], [], [], [], collections.Counter()
    unknown = collections.Counter()
    for row in fetch_rows():
        div = (row.get("Div") or "").strip()
        name = NAME_OVERRIDE.get(div) or common.LEAGUE_NAMES.get(div)
        if not name:
            skipped_league.append(div)
            continue
        ko = kickoff(row)
        if ko is None or ko <= now or ko > horizon:
            skipped_started.append((div, row.get("Date")))
            continue
        home_raw, away_raw = (row.get("HomeTeam") or "").strip(), (row.get("AwayTeam") or "").strip()
        home, away = P.resolve(home_raw), P.resolve(away_raw)
        if not home or not away:
            skipped_unknown.append((div, home_raw, away_raw))
            unknown[home_raw if not home else away_raw] += 1
            continue
        cairo = ko.astimezone(predictor_mod.timezone(timedelta(hours=2)) if False else timezone(timedelta(hours=2)))
        date_s, time_s = cairo.date().isoformat(), cairo.strftime("%H:%M")
        if (date_s, home, away) in seen:
            continue
        r = P.predict(home, away)
        if not r.get("ok"):
            skipped_unknown.append((div, home, away))
            continue
        pr = r["probabilities"]
        p = [pr["home_win"], pr["draw"], pr["away_win"]]
        added.append({
            "date": date_s, "time": time_s, "competition": name,
            "home": home, "away": away, "p": p,
            "pick": ["H", "D", "A"][p.index(max(p))],
            "recorded_at": datetime.now(timezone.utc).date().isoformat(),
            "result": None, "hit": None,
            "kickoff_utc": ko.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "verified": False, "model": r.get("model", "v1"),
            "source": "football-data.co.uk fixtures",
        })
        per_comp[name] += 1

    print("added", len(added), "| already recorded", len(seen), "| unknown team", len(skipped_unknown),
          "| started/past", len(skipped_started), "| league not covered", len(set(skipped_league)))
    for k, v in per_comp.most_common():
        print("  +", k, v)
    if unknown:
        print("unknown teams:", dict(unknown.most_common(12)))
    if write and added:
        entries.extend(added)
        rec["entries"] = entries
        rec["updated"] = datetime.now(timezone.utc).date().isoformat()
        rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print("written:", rec_path)
    elif not write:
        print("dry run — pass --write to save")


if __name__ == "__main__":
    main()
