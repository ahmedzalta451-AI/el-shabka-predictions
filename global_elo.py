# -*- coding: utf-8 -*-
"""One global rating scale: domestic results + Champions League / Europa League results.
Same Elo as the old per-league rating (K=20, home advantage 60); the only difference is
that every team lives on ONE scale and cross-border matches link the leagues."""
K = 20.0
HOME_ADV = 60.0


def expected(rh, ra):
    return 1.0 / (1.0 + 10 ** (-((rh + HOME_ADV) - ra) / 400.0))


def apply_match(ratings, home, away, hg, ag):
    rh, ra = ratings.get(home, 1500.0), ratings.get(away, 1500.0)
    s = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
    e = expected(rh, ra)
    ratings[home] = rh + K * (s - e)
    ratings[away] = ra - K * (s - e)


# ---------------------------------------------------------------- keeping the scale current
# domestic results: football-data.co.uk (same source the model was built from)
# Champions League / Europa League results: ESPN scoreboard (same source the result recorder uses)
import csv
import io
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

UA = "Mozilla/5.0 (compatible; el-shabka-global-elo)"
MAIN = ["E0", "SP1", "D1", "I1", "F1", "N1", "P1", "T1", "G1", "E1"]
EXTRA = ["NOR", "AUT", "DNK", "SWZ", "POL", "ROU", "SWE", "IRL", "FIN", "RUS"]
CUR_SEASON = "2627"
ESPN_COMPS = ["uefa.champions", "uefa.europa"]


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8-sig", "replace")


def _domestic(code, since):
    """[(date, home, away, hg, ag)] from football-data.co.uk, only rows on/after `since`. Raises on fetch failure."""
    if code in MAIN:
        rows = csv.DictReader(io.StringIO(_get("https://football-data.co.uk/mmz4281/%s/%s.csv" % (CUR_SEASON, code))))
        hk, ak, gh, ga, dk = "HomeTeam", "AwayTeam", "FTHG", "FTAG", "Date"
    else:
        rows = csv.DictReader(io.StringIO(_get("https://football-data.co.uk/new/%s.csv" % code)))
        hk, ak, gh, ga, dk = "Home", "Away", "HG", "AG", "Date"
    out = []
    for r in rows:
        try:
            d = datetime.strptime(r[dk], "%d/%m/%Y").date()
            if d < since:
                continue
            out.append((d, r[hk], r[ak], int(r[gh]), int(r[ga])))
        except (KeyError, ValueError, TypeError):
            continue
    return out


def _espn(comp, day):
    url = "https://site.api.espn.com/apis/site/v2/sports/soccer/%s/scoreboard?dates=%s" % (comp, day.strftime("%Y%m%d"))
    data = json.loads(_get(url))
    out = []
    for ev in data.get("events", []):
        cs = (ev.get("competitions") or [{}])[0].get("competitors", [])
        t = {c.get("homeAway"): c for c in cs}
        if "home" not in t or "away" not in t:
            continue
        if ev.get("status", {}).get("type", {}).get("name") != "STATUS_FULL_TIME":
            continue  # extra time and penalties are left out, same as in the model's training data
        try:
            out.append((day, t["home"]["team"]["displayName"], t["away"]["team"]["displayName"],
                        int(t["home"]["score"]), int(t["away"]["score"])))
        except (TypeError, ValueError, KeyError):
            continue
    return out


def refresh(state, resolve, league_of, today=None):
    """state: parsed data/global_elo.json. resolve(name)->team name or None. league_of(team)->league.
    Returns (new_state or None if nothing changed, log). Any fetch failure -> (None, log): nothing is written."""
    log = []
    today = today or date.today()
    as_of = date.fromisoformat(state["as_of"])
    since = as_of - timedelta(days=7)
    applied = set(state.get("applied", []))
    events = []
    try:
        with ThreadPoolExecutor(8) as ex:
            futs = [(c, ex.submit(_domestic, c, since)) for c in MAIN + EXTRA]
            days = [since + timedelta(days=i) for i in range((today - since).days + 1)]
            efuts = [(comp, d, ex.submit(_espn, comp, d)) for comp in ESPN_COMPS for d in days]
            for c, f in futs:
                events += [(e, "dom") for e in f.result()]
            for comp, d, f in efuts:
                events += [(e, "cross") for e in f.result()]
    except Exception as exc:  # noqa: BLE001
        return None, ["fetch failed, nothing written: %s" % str(exc)[:120]]
    events.sort(key=lambda x: (x[0][0], x[1] != "dom"))
    ratings = dict(state["ratings"])
    n_new = n_skip = 0
    newest = as_of
    for (d, h, a, hg, ag), kind in events:
        if kind == "cross":
            h, a = resolve(h), resolve(a)
            if not h or not a or league_of(h) == league_of(a):
                n_skip += 1
                continue
        if h not in ratings or a not in ratings:
            n_skip += 1
            continue
        key = "%s|%s|%s" % (d.isoformat(), h, a)
        if key in applied:
            continue
        apply_match(ratings, h, a, hg, ag)
        applied.add(key)
        n_new += 1
        newest = max(newest, d)
        log.append("applied %s %s-%s %s (%s)" % (h, hg, ag, a, kind))
    if not n_new:
        return None, log + ["no new matches (%d skipped: unrated team or not covered)" % n_skip]
    cutoff = (newest - timedelta(days=21)).isoformat()
    new = dict(state)
    new.update({"ratings": {t: round(v, 2) for t, v in ratings.items()}, "as_of": newest.isoformat(),
                "applied": sorted(k for k in applied if k.split("|")[0] >= cutoff),
                "n_matches": state.get("n_matches", 0) + n_new})
    return new, log
