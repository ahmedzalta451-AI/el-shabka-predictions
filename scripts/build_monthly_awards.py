# -*- coding: utf-8 -*-
"""Monthly award: best player of each big-five league for the completed month.

Measure (ours, printed on the page in one line):
    نقطة لكل ماتش بدأ فيها + ٢ لكل هدف + ١.٥ لكل صناعة + نقطة لكل فوز للفريق + ٠.٥ للتعادل
Position-fair: a keeper or defender at a team that wins every week collects starts + wins,
so the award is not automatically an attacker. Minimum 4 starts in the month.

Usage: python scripts/build_monthly_awards.py [--league eng.1] [--month 2026-11]
Writes data/players/monthly_awards.json (merging per-league results).
"""
import json
import os
import sys
import time
import calendar
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_team_of_week as tow  # noqa: E402

CACHE = "/tmp/month_cache"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "players", "monthly_awards.json")
MIN_STARTS = 2          # أرضية صغيرة؛ الشرط الحقيقي نص ماتشات الفريق في الشهر
TABLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tables.json")
W_GOAL, W_ASSIST, W_WIN, W_DRAW = 2.0, 1.5, 1.0, 0.5


def month_window(month=None):
    today = datetime.now(timezone.utc).date()
    if month:
        y, m = [int(x) for x in month.split("-")]
    else:
        first = today.replace(day=1)
        prev = first - timedelta(days=1)
        y, m = prev.year, prev.month
    days = calendar.monthrange(y, m)[1]
    return y, m, ["%04d%02d%02d" % (y, m, d) for d in range(1, days + 1)]


def cached_get(key, url):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, key + ".json")
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    data = tow._get(url)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return data


def league_clubs(slug):
    """أندية الدوري من جدول الترتيب بتاعنا — عشان فرق الدرجة التانية اللي بتتسرّب في فيد ESPN ما تدخلش."""
    try:
        d = json.load(open(TABLES, encoding="utf-8"))
        rows = (d.get("competitions", {}).get(slug) or {}).get("rows") or []
        return {r["team"] for r in rows if r.get("team")}
    except Exception:  # noqa: BLE001
        return set()


def league_rows(slug, comp, month=None):
    y, m, days = month_window(month)
    events, seen = [], set()
    for day in days:
        try:
            board = cached_get("%s-%s" % (comp, day), tow.BASE + comp + "/scoreboard?dates=" + day)
        except Exception:  # noqa: BLE001
            continue
        for ev in board.get("events") or []:
            eid = str(ev.get("id"))
            if eid in seen:
                continue
            seen.add(eid)
            if tow._final(((ev.get("status") or {}).get("type") or {}).get("name")):
                events.append(ev)
    clubs = league_clubs(slug)
    rows = {}
    team_matches = {}
    matches = 0
    for ev in events:
        cs = (ev.get("competitions") or [{}])[0].get("competitors") or []
        if len(cs) < 2:
            continue
        home = [c for c in cs if c.get("homeAway") == "home"]
        away = [c for c in cs if c.get("homeAway") == "away"]
        if not home or not away:
            continue
        try:
            hs = int(home[0].get("score"))
            as_ = int(away[0].get("score"))
        except (TypeError, ValueError):
            continue
        try:
            s = cached_get("sum-%s" % ev.get("id"), tow.BASE + comp + "/summary?event=" + str(ev.get("id")))
        except Exception:  # noqa: BLE001
            continue
        matches += 1
        for r in s.get("rosters") or []:
            team = tow._team_name(r)
            if clubs and team not in clubs:
                continue
            team_matches[team] = team_matches.get(team, 0) + 1
            won = (team == tow._team_name(home[0]) and hs > as_) or (team == tow._team_name(away[0]) and as_ > hs)
            drew = hs == as_
            for p in r.get("roster") or []:
                if not p.get("starter"):
                    continue
                st = tow.stat_map(p)
                if not st.get("appearances"):
                    continue
                a = p.get("athlete") or {}
                name = a.get("displayName") or "-"
                k = (name, team)
                row = rows.setdefault(k, {"name": name, "team": team, "pos": ((p.get("position") or {}).get("abbreviation")) or "",
                                          "starts": 0, "goals": 0, "assists": 0, "wins": 0, "draws": 0})
                row["starts"] += 1
                row["goals"] += int(st.get("totalGoals", 0))
                row["assists"] += int(st.get("goalAssists", 0))
                row["wins"] += 1 if won else 0
                row["draws"] += 1 if drew else 0
    out = []
    for row in rows.values():
        need = max(MIN_STARTS, -(-team_matches.get(row["team"], 0) // 2))
        if row["starts"] < need:
            continue
        row["points"] = round(row["starts"] + W_GOAL * row["goals"] + W_ASSIST * row["assists"]
                              + W_WIN * row["wins"] + W_DRAW * row["draws"], 1)
        out.append(row)
    out.sort(key=lambda r: (-r["points"], -r["goals"], -r["assists"], r["name"]))
    needs = sorted({max(MIN_STARTS, -(-n // 2)) for n in team_matches.values()}) if team_matches else []
    return {"slug": slug, "comp": comp, "matches": matches, "top": out[:10], "n_qualified": len(out),
            "need_starts": needs[0] if len(needs) == 1 else needs, "teams": len(team_matches)}


def main():
    month = None
    only = None
    for a in sys.argv[1:]:
        if a.startswith("--month="):
            month = a.split("=", 1)[1]
        if a.startswith("--league="):
            only = a.split("=", 1)[1]
    y, m, _ = month_window(month)
    data = {}
    if os.path.exists(OUT):
        try:
            data = json.load(open(OUT, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            data = {}
    data.setdefault("month", "%04d-%02d" % (y, m))
    data["min_starts"] = MIN_STARTS
    data["measure"] = "نقطة لكل ماتش بدأ فيها + ٢ لكل هدف + ١.٥ لكل صناعة + نقطة لكل فوز للفريق + ٠.٥ للتعادل"
    leagues = data.setdefault("leagues", {})
    for slug, comp, ar in tow.COMPS:
        if only and comp != only:
            continue
        res = league_rows(slug, comp, month)
        res["name_ar"] = ar
        leagues[comp] = res
        best = res["top"][0] if res["top"] else None
        print("%-8s matches %3d qualified %3d | %s" % (comp, res["matches"], res["n_qualified"],
                                                       (best["name"] + " " + str(best["points"])) if best else "-"))
    data["generated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
