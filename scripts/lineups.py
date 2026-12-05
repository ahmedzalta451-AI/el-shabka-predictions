# -*- coding: utf-8 -*-
"""Lineup collector (append-only dataset for FUTURE training; nothing here feeds the live model).

For every fixture we hold in Premier League, La Liga and Champions League it stores what the ESPN summary feed returns
at different moments: before kickoff (every 15-minute pass from 75 min before to 10 min after kickoff), and once after
the match. Each capture is appended to data/lineups/<competition-slug>/<espn-event-id>.json with its fetch time, the
source URL and the match status, so a later reader can tell what was known an hour before kickoff from what changed late.
A pass that finds no lineup is recorded as such. Nothing is invented and nothing before the first fetch is backfilled;
matches that were already finished when collection started get one "post_late" capture, clearly labelled.

Injuries: the ESPN summary has no injury list for these competitions (checked 2026-12-05); every capture records
whether the field exists and how many entries it has, so silence is never mistaken for "no injuries".
"""
import json
import hashlib
import time
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
COMPS = {"premier-league": ("eng.1", "الدوري الإنجليزي"),
         "la-liga": ("esp.1", "الدوري الإسباني"),
         "champions-league": ("uefa.champions", "دوري أبطال أوروبا")}
PRE_WINDOW_MIN = 75      # start capturing this long before kickoff
PRE_GRACE_MIN = 10       # and keep going this long after kickoff (lineups sometimes only show at the start)
LATE_AFTER_H = 3         # a final status first seen later than this after kickoff is labelled post_late
UA = "el-shabka-lineups"
SCHEMA = 1


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def _is_final(name):
    return name in ("STATUS_FULL_TIME", "STATUS_FINAL", "STATUS_FINAL_AET", "STATUS_FINAL_PEN", "STATUS_AFTER_EXTRA_TIME",
                    "STATUS_FULL_TIME_AET", "STATUS_PENALTY_SHOOTOUT_FINAL") or "FINAL" in (name or "") or "FULL_TIME" in (name or "")


def parse_summary(s):
    """Compact, lossless-enough record of what the summary carried."""
    teams = {}
    present = False
    for r in s.get("rosters") or []:
        side = r.get("homeAway")
        roster = r.get("roster") or []
        starters, subs = [], []
        for p in roster:
            a = p.get("athlete") or {}
            item = {"id": a.get("id"), "name": a.get("displayName"), "jersey": p.get("jersey"),
                    "pos": (p.get("position") or {}).get("abbreviation"), "place": p.get("formationPlace")}
            if p.get("starter"):
                starters.append(item)
            else:
                item["subbed_in"] = bool(p.get("subbedIn")); item["subbed_out"] = bool(p.get("subbedOut"))
                sf = (p.get("subbedInFor") or {}).get("athlete") or {}
                if sf: item["in_for"] = sf.get("displayName")
                subs.append(item)
        if starters:
            present = True
        t = r.get("team") or {}
        teams[side] = {"team": t.get("displayName"), "espn_team_id": t.get("id"), "formation": r.get("formation"),
                       "starters": starters, "bench": subs}
    ke = []
    for e in s.get("keyEvents") or []:
        ke.append({"id": e.get("id"), "type": (e.get("type") or {}).get("type"), "text": e.get("text"),
                   "clock": (e.get("clock") or {}).get("displayValue"), "period": (e.get("period") or {}).get("number"),
                   "team": (e.get("team") or {}).get("displayName"), "scoring": e.get("scoringPlay"), "wallclock": e.get("wallclock")})
    inj = s.get("injuries")
    return {"lineups_present": present, "teams": teams, "key_events": ke,
            "injuries": {"summary_has_injuries_field": inj is not None, "entries": len(inj) if isinstance(inj, list) else 0}}


def lineup_hash(parsed):
    core = {side: [t.get("formation"), [p["id"] for p in t["starters"]], sorted(p["id"] for p in t["bench"])] for side, t in sorted(parsed["teams"].items())}
    return hashlib.sha1(json.dumps(core, sort_keys=True).encode()).hexdigest()[:12]


def _our_kickoff(e):
    k = e.get("kickoff_utc")
    try:
        if k:
            return _parse_dt(k)
        return datetime.fromisoformat(e["date"] + "T" + e["time"]).replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def scoreboard(comp_code, day):
    j = _get(BASE + comp_code + "/scoreboard?dates=" + day.strftime("%Y%m%d"))
    out = []
    for ev in j.get("events", []):
        cs = (ev.get("competitions") or [{}])[0].get("competitors", [])
        t = {c.get("homeAway"): c for c in cs}
        if "home" in t and "away" in t:
            out.append({"id": ev["id"], "date": ev.get("date"), "status": (ev.get("status") or {}).get("type", {}).get("name"),
                        "home": t["home"]["team"]["displayName"], "away": t["away"]["team"]["displayName"]})
    return out


def collect(entries, resolve, store, now=None, days=None, budget_s=30, only_finished=False):
    """entries: record.json entries. store: object with get(path)->(obj|None, token) and put(path, obj, token, message).
    Returns a log dict. Never raises for a single match; a failure is logged and retried on the next pass."""
    t0 = time.time()
    now = now or datetime.now(timezone.utc)
    log = {"captured": [], "looked_nothing": 0, "skipped": 0, "errors": []}
    days = days or [(now + timedelta(days=d)).date() for d in (-1, 0, 1)]
    by_name = {v[1]: (k, v[0]) for k, v in COMPS.items()}
    ours = []
    for e in entries:
        if e.get("competition") not in by_name:
            continue
        ko = _our_kickoff(e)
        if ko is None:
            continue
        mins = (ko - now).total_seconds() / 60
        if mins > PRE_WINDOW_MIN or mins < -24 * 60 * 3:      # not yet in window, or older than 3 days (handled by backfill)
            if not (only_finished and e.get("result")):
                continue
        ours.append((e, ko, by_name[e["competition"]]))
    if not ours:
        return log
    boards = {}
    for e, ko, (slug, code) in ours:
        if time.time() - t0 > budget_s:
            log["errors"].append("time budget reached"); break
        for d in days:
            if (slug, d) not in boards:
                try:
                    boards[(slug, d)] = scoreboard(code, d)
                except Exception as exc:  # noqa: BLE001
                    boards[(slug, d)] = []; log["errors"].append("scoreboard %s %s: %s" % (slug, d, str(exc)[:60]))
        evs = [x for d in days for x in boards.get((slug, d), [])]
        ev = next((x for x in evs if resolve(x["home"]) == e["home"] and resolve(x["away"]) == e["away"]), None)
        if not ev:
            log["skipped"] += 1; continue
        try:
            _one(e, ko, slug, code, ev, store, now, log, only_finished)
        except Exception as exc:  # noqa: BLE001
            log["errors"].append("%s %s-%s: %s" % (ev["id"], e["home"], e["away"], str(exc)[:80]))
    return log


def _one(e, ko, slug, code, ev, store, now, log, only_finished):
    path = "data/lineups/%s/%s.json" % (slug, ev["id"])
    obj, token = store.get(path)
    if obj and obj.get("complete"):
        log["skipped"] += 1; return
    status = ev["status"] or ""
    mins = (ko - now).total_seconds() / 60
    final = _is_final(status)
    caps = (obj or {}).get("captures", [])
    kind = None
    if final:
        kind = "post" if (now - ko) < timedelta(hours=LATE_AFTER_H) else "post_late"
    elif only_finished:
        return
    elif status in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_SUSPENDED", "STATUS_ABANDONED"):
        if any(c["type"] == "status_only" for c in caps):
            return
        kind = "status_only"
    elif mins <= PRE_WINDOW_MIN and mins >= -PRE_GRACE_MIN:
        kind = "pre" if mins > 0 else "start"
    elif mins < -PRE_GRACE_MIN and not any(c.get("lineups_present") for c in caps):
        kind = "start"          # in play and we never saw a lineup: look once more per pass until we do
    if not kind:
        log["skipped"] += 1; return
    url = BASE + code + "/summary?event=" + ev["id"]
    s = _get(url)
    parsed = parse_summary(s)
    h = lineup_hash(parsed) if parsed["lineups_present"] else None
    cap = {"fetched_at": _iso(now), "type": kind, "status": status, "minutes_to_kickoff": round(mins, 1), "source": url,
           "lineups_present": parsed["lineups_present"], "lineup_hash": h, "injuries": parsed["injuries"]}
    prev_same = next((c for c in reversed(caps) if h and c.get("lineup_hash") == h and c.get("teams")), None)
    if prev_same and kind in ("pre", "start"):
        cap["teams"] = None; cap["unchanged_since"] = prev_same["fetched_at"]      # same lineup as an earlier capture: not stored twice
    else:
        cap["teams"] = parsed["teams"] if parsed["lineups_present"] else None
    cap["key_events"] = parsed["key_events"] if kind in ("post", "post_late") else None
    if kind == "post_late":
        cap["note"] = "fetched %.0f hours after kickoff, not a shortly-after capture" % ((now - ko).total_seconds() / 3600)
    if not obj:
        obj = {"schema": SCHEMA, "event_id": ev["id"], "competition": e["competition"], "competition_slug": slug, "espn_comp": code,
               "home": e["home"], "away": e["away"], "espn_home": ev["home"], "espn_away": ev["away"],
               "kickoff_utc": _iso(ko), "espn_kickoff_utc": ev.get("date"), "captures": [], "complete": False}
    obj["captures"].append(cap)
    if kind in ("post", "post_late", "status_only"):
        obj["complete"] = True
    store.put(path, obj, token, "Lineups: %s %s-%s (%s)" % (kind, e["home"], e["away"], ev["id"]))
    if parsed["lineups_present"] or kind in ("post", "post_late"):
        log["captured"].append("%s %s-%s %s" % (kind, e["home"], e["away"], "lineup" if parsed["lineups_present"] else "no lineup"))
    else:
        log["looked_nothing"] += 1


class FileStore:
    """Local files (used for the one-off backfill; the cron uses the GitHub API)."""
    def __init__(self, root):
        self.root = root

    def get(self, path):
        p = self.root / path
        if not p.exists():
            return None, None
        return json.loads(p.read_text(encoding="utf-8")), None

    def put(self, path, obj, token, message):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def backfill_finished(root, entries, resolve):
    """One-off: finished matches we hold that have no file yet get one post_late capture (clearly labelled)."""
    from pathlib import Path
    store = FileStore(Path(root))
    by_date = {}
    for e in entries:
        if e.get("result") and e.get("competition") in {v[1] for v in COMPS.values()}:
            by_date.setdefault(e["date"], []).append(e)
    total = {"captured": [], "looked_nothing": 0, "skipped": 0, "errors": []}
    for d, es in sorted(by_date.items()):
        day = datetime.strptime(d, "%Y-%m-%d").date()
        lg = collect(es, resolve, store, days=[day - timedelta(days=1), day, day + timedelta(days=1)], only_finished=True)
        for k in ("captured", "errors"):
            total[k] += lg[k]
        total["skipped"] += lg["skipped"]
    return total


if __name__ == "__main__":
    import sys
    from pathlib import Path
    ROOT = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(ROOT))
    import predictor as pr
    P = pr.Predictor()
    rec = json.loads((ROOT / "data" / "record.json").read_text(encoding="utf-8"))["entries"]
    if "--backfill-finished" in sys.argv:
        print(json.dumps(backfill_finished(ROOT, rec, P.resolve), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(collect(rec, P.resolve, FileStore(ROOT)), ensure_ascii=False, indent=1))
