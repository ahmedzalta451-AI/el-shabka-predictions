# -*- coding: utf-8 -*-
"""Shared match data for the season-wide views: the matchday XI, the season XI, the three lines and the
player awards. Everything comes from ESPN's own scoreboards and match summaries for finished fixtures.

Two different numbers live here and they are never mixed:

  points  - the award measure, printed on the pages in one line a reader can redo:
            start 1, sub 0.5, goal 2, assist 1.5, team win 1, draw 0.5,
            clean sheet 2 for a defender or keeper who started, save 0.25 for a keeper.
            It is position-fair: a defender at a team that keeps a clean sheet collects as much as a
            forward who scores.

  score   - the weekly XI's own score (the one already printed on the page since it was built).

ESPN publishes no round numbers for these leagues, so a "matchday" is rebuilt from the fixture list: walking
the finished matches in date order, a window closes as soon as it holds one match for every club (ten in a
20-club league, nine in an 18-club one) or as soon as the next match would repeat a club. In England, Italy,
Germany and France that reproduces the real rounds exactly. In Spain the feed's schedule is staggered, so the
window is a date window rather than a numbered round - which is why no page ever prints a round number.

Match rows are cached in data/players/season_matches.json so a daily retrain only fetches what is new:
    players: [name, team, group, starter, goals, assists, saves, conceded, result]   result = W/D/L
"""
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
UA = "el-shabka-season"
LEAGUES = [("eng.1", "premier-league", "الدوري الإنجليزي"),
           ("esp.1", "la-liga", "الدوري الإسباني"),
           ("ita.1", "serie-a", "الدوري الإيطالي"),
           ("ger.1", "bundesliga", "الدوري الألماني"),
           ("fra.1", "ligue-1", "الدوري الفرنسي")]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_FILE = os.path.join(ROOT, "data", "players", "season_matches.json")
SUMMARY_DIR = "/tmp/season_cache"
TABLES = os.path.join(ROOT, "data", "tables.json")

W_GOAL, W_ASSIST, W_WIN, W_DRAW, W_CS, W_SAVE = 2.0, 1.5, 1.0, 0.5, 2.0, 0.25
SLOTS = [("GK", 1), ("DF", 4), ("MF", 3), ("FW", 3)]
FORMATION = "4-3-3"


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _final(name):
    return any(k in (name or "") for k in ("FULL_TIME", "FINAL"))


def group_of(pos):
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


def _stat(entry):
    out = {}
    for s in entry.get("stats") or []:
        n = s.get("name")
        if n:
            try:
                out[n] = float(s.get("value") or 0)
            except (TypeError, ValueError):
                out[n] = 0.0
    return out


def _team_name(side):
    t = side.get("team") or {}
    return t.get("displayName") or t.get("name") or "-"


def clubs(slug):
    """The clubs of this league, from the table the site itself serves - never from memory."""
    try:
        d = json.load(open(TABLES, encoding="utf-8"))
        key = dict((s, c) for s, c, _ in LEAGUES).get(slug, slug)
        rows = (d.get("competitions", {}).get(key) or {}).get("rows") or []
        return {r["team"] for r in rows if r.get("team")}
    except Exception:                                  # noqa: BLE001
        return set()


def _months(now=None):
    now = now or datetime.utcnow()
    y, m = 2026, 8
    out = []
    while (y, m) <= (now.year, now.month):
        out.append("%04d%02d" % (y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def _load_summary(slug, eid):
    os.makedirs(SUMMARY_DIR, exist_ok=True)
    p = os.path.join(SUMMARY_DIR, "%s-%s.json" % (slug, eid))
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:                              # noqa: BLE001
            pass
    try:
        d = _get(BASE + slug + "/summary?event=" + str(eid))
    except Exception:                                  # noqa: BLE001
        return None
    try:
        json.dump(d, open(p, "w", encoding="utf-8"))
    except Exception:                                  # noqa: BLE001
        pass
    return d


def _rows_for(slug, ev):
    d = _load_summary(slug, ev["id"])
    if not d:
        return None
    players = []
    for r in d.get("rosters") or []:
        team = _team_name(r)
        conceded = ev["as"] if team == ev["home"] else ev["hs"]
        if team == ev["home"]:
            res = "W" if ev["hs"] > ev["as"] else ("D" if ev["hs"] == ev["as"] else "L")
        else:
            res = "W" if ev["as"] > ev["hs"] else ("D" if ev["as"] == ev["hs"] else "L")
        for p in r.get("roster") or []:
            st = _stat(p)
            if not st.get("appearances"):
                continue
            grp = group_of((p.get("position") or {}).get("abbreviation"))
            if not grp:
                continue
            a = p.get("athlete") or {}
            players.append([a.get("displayName") or "-", team, grp, bool(p.get("starter")),
                            int(st.get("totalGoals", 0)), int(st.get("goalAssists", 0)),
                            int(st.get("saves", 0)), conceded, res])
    return players


def fetch(leagues=None, workers=6, verbose=True):
    """Fill the cache with every finished big-five match this season. Only missing matches hit the network."""
    cache = load()
    have = cache.get("matches") or {}
    todo = []
    for slug, comp, ar in LEAGUES:
        if leagues and slug not in leagues:
            continue
        cl = clubs(slug)
        for month in _months():
            try:
                board = _get(BASE + slug + "/scoreboard?dates=" + month + "&limit=100")
            except Exception as e:                     # noqa: BLE001
                if verbose:
                    print("scoreboard fail", slug, month, e)
                continue
            for ev in board.get("events") or []:
                st = ((ev.get("status") or {}).get("type") or {})
                if not _final(st.get("name")):
                    continue
                cs = (ev.get("competitions") or [{}])[0].get("competitors") or []
                home = [c for c in cs if c.get("homeAway") == "home"]
                away = [c for c in cs if c.get("homeAway") == "away"]
                if not home or not away:
                    continue
                try:
                    hs, as_ = int(home[0].get("score")), int(away[0].get("score"))
                except (TypeError, ValueError):
                    continue
                h, a = _team_name(home[0]), _team_name(away[0])
                if cl and (h not in cl or a not in cl):
                    continue
                eid = str(ev.get("id"))
                if eid in have:
                    continue
                todo.append((slug, ar, eid, {"id": eid, "date": (ev.get("date") or "")[:10],
                                             "home": h, "away": a, "hs": hs, "as": as_}))
    if verbose:
        print("new matches to fetch:", len(todo), flush=True)

    def work(item):
        slug, ar, eid, ev = item
        rows = _rows_for(slug, ev)
        if rows is None:
            return None
        return eid, {"league": slug, "league_ar": ar, "date": ev["date"], "home": ev["home"],
                     "away": ev["away"], "hs": ev["hs"], "as": ev["as"], "players": rows}

    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for res in ex.map(work, todo):
                if res:
                    have[res[0]] = res[1]
                time.sleep(0)
    cache["matches"] = have
    cache["updated"] = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    save(cache)
    return cache


def load():
    if os.path.exists(CACHE_FILE):
        try:
            return json.load(open(CACHE_FILE, encoding="utf-8"))
        except Exception:                              # noqa: BLE001
            pass
    return {"matches": {}}


def save(cache):
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))


def league_matches(cache, slug):
    out = [m for m in (cache.get("matches") or {}).values() if m.get("league") == slug]
    out.sort(key=lambda m: (m["date"], m["home"]))
    return out


def windows(slug, matches):
    """Finished matches grouped into matchdays: every club once, teams/2 matches, in date order."""
    half = (len(clubs(slug)) // 2) or 9
    out, cur, teams = [], [], set()
    for m in matches:
        if len(cur) < half and m["home"] not in teams and m["away"] not in teams:
            cur.append(m)
            teams.update([m["home"], m["away"]])
        else:
            out.append(cur)
            cur = [m]
            teams = {m["home"], m["away"]}
    if cur:
        out.append(cur)
    res = []
    for i, blk in enumerate(out, 1):
        if not blk:
            continue
        dates = sorted(m["date"] for m in blk)
        # A window counts as a matchday once it holds at least half a round: below that it is the first
        # fixture or two of a round still being played, and it gets its XI when the rest of it lands.
        res.append({"index": i, "from": dates[0], "to": dates[-1], "matches": blk,
                    "complete": len(blk) >= (half + 1) // 2})
    return res


def player_points(p):
    """p = [name, team, group, starter, goals, assists, saves, conceded, result]."""
    name, team, grp, starter, g, a, sv, conc, res = p
    s = 1.0 if starter else 0.5
    s += W_GOAL * g + W_ASSIST * a
    s += W_WIN if res == "W" else (W_DRAW if res == "D" else 0.0)
    if grp in ("GK", "DF") and starter and conc == 0:
        s += W_CS
    if grp == "GK":
        s += W_SAVE * sv
    return round(s, 2)


def aggregate(matches, min_share=0.5):
    """Sum of points per player over the given matches, keeping only players who started at least half of
    their club's matches in the window."""
    team_matches = {}
    for m in matches:
        team_matches[m["home"]] = team_matches.get(m["home"], 0) + 1
        team_matches[m["away"]] = team_matches.get(m["away"], 0) + 1
    acc = {}
    for m in matches:
        for p in m["players"]:
            k = (p[0], p[1])
            r = acc.setdefault(k, {"name": p[0], "team": p[1], "group": p[2], "points": 0.0,
                                   "starts": 0, "apps": 0, "goals": 0, "assists": 0, "saves": 0,
                                   "clean_sheets": 0, "wins": 0})
            r["points"] += player_points(p)
            r["apps"] += 1
            r["starts"] += 1 if p[3] else 0
            r["goals"] += p[4]
            r["assists"] += p[5]
            r["saves"] += p[6]
            r["wins"] += 1 if p[8] == "W" else 0
            if p[2] in ("GK", "DF") and p[3] and p[7] == 0:
                r["clean_sheets"] += 1
    out = []
    for r in acc.values():
        need = max(1, int(team_matches.get(r["team"], 0) * min_share + 0.5))
        if r["starts"] < need:
            continue
        r["points"] = round(r["points"], 1)
        out.append(r)
    out.sort(key=lambda r: (-r["points"], -r["goals"], -r["assists"], r["name"]))
    return out


def best_xi(rows):
    """4-3-3 from the rows, each line filled from its own pool. A line with fewer candidates than slots
    stays short rather than borrowing from another line."""
    xi, short = [], []
    for grp, n in SLOTS:
        pool = [r for r in rows if r["group"] == grp]
        take = pool[:n]
        if len(take) < n:
            short.append({"group": grp, "have": len(take), "want": n})
        for r in take:
            xi.append(dict(r, slot=grp))
    return xi, short
