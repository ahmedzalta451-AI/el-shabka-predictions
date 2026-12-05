# -*- coding: utf-8 -*-
"""Team of the week: best XI from the last seven days of big-five matches, built only from what ESPN actually returns.

Every number on the page comes from the ESPN match summary for a finished fixture in the window: goals, assists,
shots on target, saves, goals conceded, cards. ESPN does not publish minutes for these competitions (checked
2026-12-05), so selection is "started the match", not "played well for 90 minutes", and the page says so.

The score is ours and it is printed on the page so a reader can redo it:
    goals*3 + assists*2 + shots_on_target*0.5 + 0.5 appearance - 0.5 yellow - 1.5 red - 2 own_goal
    goalkeeper: + saves*0.6 - goals_conceded*1.0
    defender:   - goals_conceded*0.4
    midfielder: - goals_conceded*0.15

Formation is fixed 4-3-3 and the groups come from the position ESPN lists for the player in that match, so a
full-back is never picked as a forward. If a group has fewer candidates than slots the XI is short and the page
says which group is short instead of borrowing a player from another line.
"""
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
COMPS = [("premier-league", "eng.1", "الدوري الإنجليزي"),
         ("la-liga", "esp.1", "الدوري الإسباني"),
         ("serie-a", "ita.1", "الدوري الإيطالي"),
         ("bundesliga", "ger.1", "الدوري الألماني"),
         ("ligue-1", "fra.1", "الدوري الفرنسي")]
UA = "el-shabka-team-of-week"
WINDOW_DAYS = 7
SLOTS = [("GK", 1), ("DF", 4), ("MF", 3), ("FW", 3)]
FORMATION = "4-3-3"
SLEEP = 0.35
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "players", "team_of_week.json")


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _final(name):
    return any(k in (name or "") for k in ("FULL_TIME", "FINAL"))


def group_of(pos):
    """ESPN position abbreviation -> line. Anything unknown returns None and the player is not considered."""
    p = (pos or "").upper()
    if not p:
        return None
    if p == "G" or p.startswith("GK"):
        return "GK"
    if any(k in p for k in ("CD", "CB", "LB", "RB", "SW", "WB", "DEF")):
        return "DF"
    if any(k in p for k in ("CM", "DM", "AM", "LM", "RM", "MF")):
        return "MF"
    if any(k in p for k in ("CF", "ST", "LW", "RW", "FW")):
        return "FW"
    if p in ("M", "F", "W"):
        return "MF" if p == "M" else "FW"
    return None


def stat_map(entry):
    out = {}
    for s in entry.get("stats") or []:
        n = s.get("name")
        if n:
            try:
                out[n] = float(s.get("value") or 0)
            except (TypeError, ValueError):
                out[n] = 0.0
    return out


def score_row(st, grp):
    s = st.get("totalGoals", 0) * 3.0 + st.get("goalAssists", 0) * 2.0 + st.get("shotsOnTarget", 0) * 0.5 + 0.5
    s -= st.get("yellowCards", 0) * 0.5 + st.get("redCards", 0) * 1.5 + st.get("ownGoals", 0) * 2.0
    conc = st.get("goalsConceded", 0)
    if grp == "GK":
        s += st.get("saves", 0) * 0.6 - conc * 1.0
    elif grp == "DF":
        s -= conc * 0.4
    elif grp == "MF":
        s -= conc * 0.15
    return round(s, 2)


def _team_name(side):
    t = side.get("team") or {}
    return t.get("displayName") or t.get("name") or "-"


def main():
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=WINDOW_DAYS)
    dates = "%s-%s" % (start.strftime("%Y%m%d"), now.strftime("%Y%m%d"))
    matches, rows, errors = [], [], []

    for slug, comp, ar in COMPS:
        # ESPN's scoreboard takes one day at a time; a date range answers 400.
        events, seen_ids = [], set()
        for d in range(WINDOW_DAYS + 1):
            day = (start + timedelta(days=d)).strftime("%Y%m%d")
            try:
                board = _get(BASE + comp + "/scoreboard?dates=" + day)
            except Exception as e:                                # noqa: BLE001
                errors.append("%s/%s: scoreboard %s" % (comp, day, e))
                continue
            time.sleep(SLEEP)
            for ev in board.get("events") or []:
                if str(ev.get("id")) in seen_ids:
                    continue
                seen_ids.add(str(ev.get("id")))
                events.append(ev)
        for ev in events:
            stt = ((ev.get("status") or {}).get("type") or {})
            if not _final(stt.get("name")):
                continue
            eid = ev.get("id")
            comps = ev.get("competitions") or [{}]
            cs = comps[0].get("competitors") or []
            home = _team_name([c for c in cs if c.get("homeAway") == "home"][0]) if any(c.get("homeAway") == "home" for c in cs) else "-"
            away = _team_name([c for c in cs if c.get("homeAway") == "away"][0]) if any(c.get("homeAway") == "away" for c in cs) else "-"
            try:
                s = _get(BASE + comp + "/summary?event=" + str(eid))
            except Exception as e:                                # noqa: BLE001
                errors.append("%s/%s: summary %s" % (comp, eid, e))
                continue
            time.sleep(SLEEP)
            seen = 0
            for r in s.get("rosters") or []:
                team = _team_name(r)
                for p in r.get("roster") or []:
                    if not p.get("starter"):
                        continue
                    grp = group_of(((p.get("position") or {}).get("abbreviation")))
                    if not grp:
                        continue
                    a = p.get("athlete") or {}
                    st = stat_map(p)
                    if not st.get("appearances"):
                        continue
                    seen += 1
                    rows.append({"name": a.get("displayName") or "-",
                                 "team": team, "comp": ar, "comp_slug": slug,
                                 "pos": ((p.get("position") or {}).get("abbreviation")) or "",
                                 "group": grp, "score": score_row(st, grp),
                                 "goals": int(st.get("totalGoals", 0)), "assists": int(st.get("goalAssists", 0)),
                                 "sot": int(st.get("shotsOnTarget", 0)), "saves": int(st.get("saves", 0)),
                                 "conceded": int(st.get("goalsConceded", 0)),
                                 "yellow": int(st.get("yellowCards", 0)), "red": int(st.get("redCards", 0))})
            matches.append({"event_id": str(eid), "comp": ar, "slug": slug, "home": home, "away": away,
                            "date": ((ev.get("date")) or "")[:10], "starters_with_stats": seen})

    # A player can start twice inside the window; keep his best match only so nobody appears twice in the XI.
    best = {}
    for r in rows:
        k = (r["name"], r["team"])
        if k not in best or r["score"] > best[k]["score"]:
            best[k] = r
    rows = sorted(best.values(), key=lambda r: (-r["score"], -r["goals"], -r["assists"], r["name"]))
    xi, used, short = [], set(), []
    for grp, n in SLOTS:
        pool = [r for r in rows if r["group"] == grp]
        take = pool[:n]
        if len(take) < n:
            short.append({"group": grp, "have": len(take), "want": n})
        for r in take:
            xi.append(dict(r, slot=grp))
        used.update(id(r) for r in take)
    bench = [r for r in rows if id(r) not in used][:7]

    out = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {"from": start.strftime("%Y-%m-%d"), "to": now.strftime("%Y-%m-%d"), "days": WINDOW_DAYS},
        "formation": FORMATION,
        "matches_counted": len(matches),
        "players_considered": len(rows),
        "matches": matches,
        "xi": xi,
        "bench": bench,
        "short": short,
        "score_note": "نقاطنا: هدف 3، صناعة 2، تسديدة على المرمى 0.5، مشاركة أساسي 0.5، إنذار -0.5، طرد -1.5، هدف عكسي -2. الحارس: تصدي 0.6 وهدف عليه -1. المدافع: -0.4 لكل هدف. الوسط: -0.15 لكل هدف.",
        "minutes_note": "ESPN مش بينشر دقايق اللاعبين في الدوريات دي، فالاختيار على أساس إنه بدأ الماتش مش على عدد الدقايق.",
        "blind_note": "المعادلة مش شايفة أي عمل دفاعي غير الأهداف اللي دخلت مرماك: مفيش تدخلات ولا تغطية ولا تمرير. عشان كده المدافعين اللي بياخدوا مكانهم في الغالب هما اللي سجلوا في الأسبوع.",
        "errors": errors,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("matches=%d players=%d xi=%d bench=%d short=%s errors=%d" %
          (len(matches), len(rows), len(xi), len(bench), short or "none", len(errors)))
    for r in xi:
        print("%-3s %-24s %-18s %5.2f  g%d a%d sot%d sv%d" % (r["slot"], r["name"], r["team"], r["score"], r["goals"], r["assists"], r["sot"], r["saves"]))
    if errors:
        print("errors:", errors[:5])


if __name__ == "__main__":
    main()
