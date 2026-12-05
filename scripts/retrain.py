# -*- coding: utf-8 -*-
"""Daily retrain of the cross-league model (v2) with guard rails.

Refreshes inputs (football-data.co.uk, ESPN scoreboards; the older CL/EL seasons are local openfootball files),
rebuilds the global-rating training set, fits a candidate, and swaps model/logreg_weights_cross.json ONLY if every
check passes. The previous weights are kept in model/previous/. Every run (swap or keep) is appended to data/retrain_log.json.
Records in data/record.json are never touched: new weights only apply to fixtures recorded afterwards.

Usage: python scripts/retrain.py [--push] [--dry]
"""
import sys, re, glob, json, os, shutil, subprocess, tempfile
from pathlib import Path
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
from common import LEAGUES, EXTRA_LEAGUES, SEASONS, read_raw, read_extra
from cl_parse import parse, mapper
import global_elo as G
import predictor as _pred

W_PATH = ROOT / "model" / "logreg_weights_cross.json"
PREV_DIR = ROOT / "model" / "previous"
LOG_PATH = ROOT / "data" / "retrain_log.json"
ESPN_CACHE = ROOT / "data" / "espn_cross_cache.json"   # local cache, not committed
RAW = ROOT / "data" / "raw"
HOLDOUT_DAYS = 45
WORSE_MARGIN = 0.005   # log-loss points; gains/losses below this were noise in the earlier evaluations
MIN_HOLDOUT = 300
SANITY_N = 500


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_log():
    try:
        return json.loads(LOG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def write_log(entry):
    log = load_log()
    log.append(entry)
    LOG_PATH.write_text(json.dumps(log[-400:], ensure_ascii=False, indent=1), encoding="utf-8")



# ------------------------------------------------------------------ 0. clean-checkout bootstrap
OF_URL = "https://raw.githubusercontent.com/openfootball/europe-champions-league/master/%s/%s.txt"   # CC0


def ensure_history():
    """On a fresh clone data/raw and data/raw_cl do not exist (they are not committed). Download what is missing."""
    RAW.mkdir(parents=True, exist_ok=True); (ROOT / "data" / "raw_cl").mkdir(parents=True, exist_ok=True)
    jobs = []
    for lg in G.MAIN:
        for s in SEASONS:
            jobs.append((RAW / ("%s_%s.csv" % (lg, s)), "https://football-data.co.uk/mmz4281/%s/%s.csv" % (s, lg), True))
    for c in G.EXTRA:
        jobs.append((RAW / ("new_%s.csv" % c), "https://football-data.co.uk/new/%s.csv" % c, True))
    for y in range(2015, 2026):
        season = "%d-%02d" % (y, (y + 1) % 100)
        for comp in ("cl", "el"):
            jobs.append((ROOT / "data" / "raw_cl" / ("%s_%s.txt" % (comp, season)), OF_URL % (season, comp), False))
    missing = [j for j in jobs if not j[0].exists() or j[0].stat().st_size < 500]
    problems = []
    with ThreadPoolExecutor(8) as ex:
        futs = [(dest, must, ex.submit(G._get, url)) for dest, url, must in missing]
        for dest, must, f in futs:
            try:
                txt = f.result()
            except Exception as exc:  # noqa: BLE001
                if must or "404" not in str(exc):
                    problems.append("%s: %s" % (dest.name, str(exc)[:80]))
                continue                                  # a missing openfootball season (404) is normal (e.g. el before 2020)
            if len(txt) < 500:
                problems.append("%s: too short" % dest.name); continue
            dest.write_text(txt, encoding="utf-8")
    return problems


def git_env():
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if "GIT_ASKPASS" not in env:
        tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not tok:
            cands = sorted(glob.glob(os.path.expanduser("~/.vault/github-*/password")))
            tok = Path(cands[0]).read_text().strip() if cands else ""
        if tok:
            ap = Path(tempfile.gettempdir()) / "shabka_askpass.sh"
            ap.write_text("#!/bin/sh\ncase \"$1\" in Username*) echo x-access-token;; *) echo '%s';; esac\n" % tok)
            ap.chmod(0o700); env["GIT_ASKPASS"] = str(ap)
    return env


# ------------------------------------------------------------------ 1. inputs
def refresh_inputs():
    """Download the current-season CSVs and the extra-league files. All-or-nothing: returns (ok, problems)."""
    jobs = []
    for lg in G.MAIN:
        jobs.append((RAW / ("%s_%s.csv" % (lg, G.CUR_SEASON)), "https://football-data.co.uk/mmz4281/%s/%s.csv" % (G.CUR_SEASON, lg), "HomeTeam"))
    for c in G.EXTRA:
        jobs.append((RAW / ("new_%s.csv" % c), "https://football-data.co.uk/new/%s.csv" % c, "Home"))
    got, problems = {}, []
    with ThreadPoolExecutor(8) as ex:
        futs = [(dest, hdr, ex.submit(G._get, url)) for dest, url, hdr in jobs]
        for dest, hdr, f in futs:
            try:
                txt = f.result()
            except Exception as exc:  # noqa: BLE001
                problems.append("%s: fetch failed (%s)" % (dest.name, str(exc)[:80])); continue
            lines = txt.strip().splitlines()
            old_rows = max(0, len(dest.read_text(encoding="utf-8-sig", errors="replace").strip().splitlines()) - 1) if dest.exists() else 0
            if len(txt) < 2000 or hdr not in lines[0]:
                problems.append("%s: not a results file" % dest.name); continue
            if len(lines) - 1 < old_rows:
                problems.append("%s: has fewer rows than the saved copy (%d < %d)" % (dest.name, len(lines) - 1, old_rows)); continue
            got[dest] = txt
    if problems:
        return False, problems
    for dest, txt in got.items():
        dest.write_text(txt, encoding="utf-8")
    return True, []


def espn_events(today):
    """ESPN CL/EL full-time results from 2026-07-01 to today, cached locally, only the last days are refetched."""
    cache = {}
    if ESPN_CACHE.exists():
        cache = json.loads(ESPN_CACHE.read_text(encoding="utf-8"))
    ev = {tuple(e[:4]): e for e in cache.get("events", [])}      # (comp, date, home, away)
    start = date(2026, 7, 1)
    if cache.get("through"):
        start = max(start, date.fromisoformat(cache["through"]) - timedelta(days=3))
    days = [start + timedelta(days=i) for i in range((today - start).days + 1)]
    with ThreadPoolExecutor(8) as ex:
        futs = [(c, d, ex.submit(G._espn, c, d)) for c in G.ESPN_COMPS for d in days]
        for c, d, f in futs:
            for (dd, h, a, hg, ag) in f.result():           # raises on failure -> whole run keeps the old model
                ev[(c, dd.isoformat(), h, a)] = [c, dd.isoformat(), h, a, hg, ag]
    ESPN_CACHE.write_text(json.dumps({"through": today.isoformat(), "events": list(ev.values())}), encoding="utf-8")
    return list(ev.values())


# ------------------------------------------------------------------ 2. training set
def build_dataset(P, today):
    frames = []
    for lg in LEAGUES:
        for s in SEASONS:
            d = read_raw(lg, s)
            if d is not None: frames.append(d)
    for c in EXTRA_LEAGUES:
        d = read_extra(c)
        if d is not None: frames.append(d)
    dom = pd.concat(frames, ignore_index=True)[["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR", "league"]].dropna()
    dom["dt"] = pd.to_datetime(dom["Date"], dayfirst=True, errors="coerce", format="mixed")
    dom = dom.dropna(subset=["dt"]).drop_duplicates(["dt", "HomeTeam", "AwayTeam"]); dom = dom[dom.FTR.isin(list("HDA"))].copy()
    dom["comp"] = "dom"; dom["hl"] = dom.league; dom["al"] = dom.league
    known = defaultdict(set)
    for r in dom.itertuples(): known[r.league].add(r.HomeTeam)
    f = mapper(known); cl = []
    for p in sorted(glob.glob(str(ROOT / "data" / "raw_cl" / "*.txt"))):
        y = int(re.search(r"(\d{4})-", p).group(1))
        for d, a, ac, b, bc, x, z in parse(p, y):
            ma, mb = f(a, ac), f(b, bc)
            if ma and mb and ma[0] != mb[0]:
                cl.append(dict(dt=pd.Timestamp(d), HomeTeam=ma[1], AwayTeam=mb[1], hl=ma[0], al=mb[0], FTHG=x, FTAG=z,
                               FTR="H" if x > z else "A" if x < z else "D", league=ma[0], comp="cl"))
    lg_of = lambda t: P.state.loc[t, "league"]
    seen = set()
    for c, d, h, a, hg, ag in espn_events(today):
        h, a = P.resolve(h), P.resolve(a)
        if not h or not a or lg_of(h) == lg_of(a): continue
        k = (d, h, a)
        if k in seen: continue
        seen.add(k)
        cl.append(dict(dt=pd.Timestamp(d), HomeTeam=h, AwayTeam=a, hl=lg_of(h), al=lg_of(a), FTHG=hg, FTAG=ag,
                       FTR="H" if hg > ag else "A" if hg < ag else "D", league=lg_of(h), comp="cl"))
    cl = pd.DataFrame(cl); cl = cl[cl.dt >= "2016-03-01"]
    df = pd.concat([dom, cl], ignore_index=True).sort_values(["dt", "comp"], kind="stable").reset_index(drop=True)
    return df, len(cl)


def features(df, feats):
    ratings = {}; last5 = defaultdict(lambda: deque(maxlen=5)); homeL = defaultdict(lambda: deque(maxlen=3)); awayL = defaultdict(lambda: deque(maxlen=3))
    pts = lambda a, b: 3 if a > b else 1 if a == b else 0
    fm = lambda q, i, d: float(np.mean([x[i] for x in q])) if q else d
    rows, ys = [], []
    for r in df.itertuples():
        h, a = (r.hl, r.HomeTeam), (r.al, r.AwayTeam); rh, ra = ratings.get(r.HomeTeam, 1500.0), ratings.get(r.AwayTeam, 1500.0)
        row = {"elo_home": rh, "elo_away": ra, "elo_diff": rh - ra, "elo_exp_home": G.expected(rh, ra),
               "form5_pts_home": fm(last5[h], 0, 1.3), "form5_gf_home": fm(last5[h], 1, 1.3), "form5_ga_home": fm(last5[h], 2, 1.3),
               "form5_pts_away": fm(last5[a], 0, 1.3), "form5_gf_away": fm(last5[a], 1, 1.3), "form5_ga_away": fm(last5[a], 2, 1.3),
               "home3_pts_home": fm(homeL[h], 0, 1.4), "away3_pts_away": fm(awayL[a], 0, 1.1), "rest_home": 5, "rest_away": 5, "match_no_home": 15}
        for lg in set(EXTRA_LEAGUES) | set(LEAGUES): row["lg_" + lg] = 1.0 if r.league == lg else 0.0
        rows.append([row[k] for k in feats]); ys.append({"H": 0, "D": 1, "A": 2}[r.FTR])
        gh, ga = int(r.FTHG), int(r.FTAG)
        G.apply_match(ratings, r.HomeTeam, r.AwayTeam, gh, ga)
        if r.comp == "dom":
            last5[h].append((pts(gh, ga), gh, ga)); last5[a].append((pts(ga, gh), ga, gh)); homeL[h].append((pts(gh, ga),)); awayL[a].append((pts(ga, gh),))
    return np.array(rows), np.array(ys)


def proba(X, mean, scale, coef, icpt):
    z = ((X - mean) / scale) @ np.array(coef).T + np.array(icpt)
    z -= z.max(1, keepdims=True); e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def nll(P, y):
    return -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))


def fit(X, y):
    mu = X.mean(0); sd = X.std(0); sd[sd < 1e-9] = 1.0
    clf = LogisticRegression(C=1.0, max_iter=2000).fit((X - mu) / sd, y)
    return dict(coef=clf.coef_.tolist(), intercept=clf.intercept_.tolist(), mean=mu.tolist(), scale=sd.tolist())



# ------------------------------------------------------------------ 2b. domestic state (team_state.csv)
STATE_PATH = ROOT / "data" / "team_state.csv"
STATE_META = ROOT / "data" / "team_state_meta.json"
STATE_BASE = "2026-11-30"          # team_state.csv was built through this date (model/metrics.json trained_until)
ELO_METHOD = ("approximation: the original Elo formula behind the stored ratings could not be reproduced, so new results are "
              "added to the stored Elo with K=20, home advantage 60, 1500 start (same constants as the global scale). "
              "Form, last-5, home/away-3, match counts and dates are recomputed exactly from the results.")


def refresh_state(df, entry):
    """Brings data/team_state.csv up to date with the results in df. Returns True if the files changed."""
    st = pd.read_csv(STATE_PATH)
    try:
        meta = json.loads(STATE_META.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        meta = {"base": STATE_BASE, "applied": []}
    applied = set(meta.get("applied", []))
    dom = df[df.comp == "dom"]
    base = pd.Timestamp(meta.get("base", STATE_BASE))
    pts = lambda a, b: 3 if a > b else 1 if a == b else 0
    elo = {r.team: float(r.elo) for r in st.itertuples()}   # one rating per team (a promoted/relegated team keeps it)
    l5 = defaultdict(lambda: deque(maxlen=5)); hL = defaultdict(lambda: deque(maxlen=3)); aL = defaultdict(lambda: deque(maxlen=3))
    cnt = defaultdict(int); last = {}
    cnt_base = defaultdict(int)
    new_keys, skipped, elo_in = [], 0, dict(elo)
    for r in dom.itertuples():
        h, a = r.HomeTeam, r.AwayTeam; gh, ga = int(r.FTHG), int(r.FTAG)
        l5[h].append((pts(gh, ga), gh, ga)); l5[a].append((pts(ga, gh), ga, gh)); hL[h].append(pts(gh, ga)); aL[a].append(pts(ga, gh))
        cnt[h] += 1; cnt[a] += 1; last[h] = last[a] = r.dt.date().isoformat()
        if r.dt <= base:
            cnt_base[h] += 1; cnt_base[a] += 1
            continue
        key = "%s|%s|%s" % (r.dt.date().isoformat(), r.HomeTeam, r.AwayTeam)
        if key in applied:
            continue
        if h not in elo or a not in elo:
            skipped += 1; continue
        e = G.expected(elo[h], elo[a]); sc = 1.0 if gh > ga else 0.5 if gh == ga else 0.0
        elo[h] += G.K * (sc - e); elo[a] -= G.K * (sc - e); new_keys.append(key)
    info = {"through": dom.dt.max().date().isoformat(), "new_results_applied": len(new_keys), "unknown_team_skipped": skipped, "elo_method": ELO_METHOD}
    # validation: for teams with no new result, the exact columns must equal what is stored (proves the recompute matches the stored pipeline)
    touched = {k for k in cnt if cnt[k] != cnt_base[k]}
    bad = []
    for r in st.itertuples():
        k = r.team
        if k in touched:
            continue
        m = lambda q, i: round(float(np.mean([x[i] for x in q])), 3) if q else None
        mine = (m(l5[k], 0), m(l5[k], 1), m(l5[k], 2), cnt[k])
        if any((a is not None and abs(a - b) > 0.0011) for a, b in zip(mine[:3], (r.form5_pts, r.form5_gf, r.form5_ga))) or mine[3] != r.matches:
            bad.append(r.team)
    if bad:
        info.update(status="refused: recompute disagrees with the stored state for %d untouched teams (e.g. %s), state left as is" % (len(bad), bad[:3]))
        entry["domestic_state"] = info; return False
    if not new_keys:
        info["status"] = "no new domestic results since the last refresh"; entry["domestic_state"] = info; return False
    out = st.copy()
    moved = 0.0
    for i, r in st.iterrows():
        k = r.team
        if k not in touched:
            continue
        out.at[i, "elo"] = round(elo[k], 1); moved = max(moved, abs(elo[k] - elo_in[k]))
        out.at[i, "form5_pts"] = round(float(np.mean([x[0] for x in l5[k]])), 3); out.at[i, "form5_gf"] = round(float(np.mean([x[1] for x in l5[k]])), 3)
        out.at[i, "form5_ga"] = round(float(np.mean([x[2] for x in l5[k]])), 3)
        if hL[k]: out.at[i, "home3_pts"] = round(float(np.mean(hL[k])), 3)
        if aL[k]: out.at[i, "away3_pts"] = round(float(np.mean(aL[k])), 3)
        out.at[i, "matches"] = cnt[k]; out.at[i, "last_date"] = last[k]
    if moved > 80:
        info["status"] = "refused: an Elo moved by %.0f points in one refresh, state left as is" % moved
        entry["domestic_state"] = info; return False
    info.update(status="updated", teams_changed=len(touched & set(st.team)), max_elo_move=round(moved, 1))
    entry["domestic_state"] = info
    out.to_csv(STATE_PATH, index=False)
    meta = {"base": meta.get("base", STATE_BASE), "through": info["through"], "applied": sorted(applied | set(new_keys)), "elo_method": ELO_METHOD}
    STATE_META.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return True


# ------------------------------------------------------------------ 3. run
def smoke_test():
    code = ("import sys;sys.path.insert(0,%r);import predictor as p;P=p.Predictor();"
            "for_pairs=[('Barcelona','Man City'),('Arsenal','Real Madrid'),('Aston Villa','Paris SG'),('Liverpool','Porto')];"
            "bad=[];\n"
            "for h,a in for_pairs:\n"
            "    r=P.predict(h,a)\n"
            "    q=list(r['probabilities'].values()) if r.get('ok') else None\n"
            "    if not q or abs(sum(q)-1)>0.002 or min(q)<0.005 or max(q)>0.995 or r.get('model')!='v2-global': bad.append((h,a,r))\n"
            "print('SMOKE_OK' if not bad else 'SMOKE_BAD %%s' %% bad)") % str(ROOT)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=str(ROOT))
    return "SMOKE_OK" in out.stdout, (out.stdout + out.stderr)[-300:]


def main(push=False, dry=False):
    today = date.today()
    entry = {"at": now_iso(), "decision": "kept", "reasons": []}
    inc = json.loads(W_PATH.read_text(encoding="utf-8"))
    try:
        gj = json.loads((ROOT / "data" / "global_elo.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        gj = {}
    problems = ensure_history()
    if problems:
        entry["reasons"] = ["could not download the history files, kept the current model"] + problems[:6]
        return finish(entry, push, dry)
    ok, problems = refresh_inputs()
    if not ok:
        entry["reasons"] = ["input fetch failed, kept the current model"] + problems[:6]
        return finish(entry, push, dry)
    P = _pred.Predictor()
    try:
        df, ncl = build_dataset(P, today)
    except Exception as exc:  # noqa: BLE001
        entry["reasons"] = ["ESPN/openfootball fetch failed, kept the current model: " + str(exc)[:120]]
        return finish(entry, push, dry)
    state_changed = False
    if not dry:
        state_changed = refresh_state(df, entry)
        if state_changed:
            P = _pred.Predictor()          # reload with the refreshed state
    prev_logged = [e for e in load_log() if e.get("n_matches")]
    entry.update(n_matches=int(len(df)), n_cross=int(ncl), data_through=df.dt.max().date().isoformat())
    prev_n = max([gj.get("n_matches", 0)] + [e["n_matches"] for e in prev_logged[-1:]])
    if len(df) < prev_n * 0.995:
        entry["reasons"] = ["new data is short: %d matches vs %d before, kept the current model" % (len(df), prev_n)]
        return finish(entry, push, dry)
    if prev_logged and prev_logged[-1]["n_matches"] == len(df) and prev_logged[-1].get("data_through") == entry["data_through"]:
        entry["reasons"] = ["no new results since the last run, nothing to retrain"]
        return finish(entry, push, dry)

    feats = inc["features"]
    X, y = features(df, feats)
    dts = df.dt.values
    hs = None
    for days in (HOLDOUT_DAYS, 90):
        cut = df.dt.max() - pd.Timedelta(days=days)
        if (df.dt > cut).sum() >= MIN_HOLDOUT:
            hs = cut; break
    if hs is None:
        entry["reasons"] = ["holdout stretch too small, kept the current model"]
        return finish(entry, push, dry)
    te = (df.dt > hs).values; tr = ~te
    entry["holdout"] = {"from": (hs + pd.Timedelta(days=1)).date().isoformat(), "to": df.dt.max().date().isoformat(), "n": int(te.sum()),
                        "n_cross": int((te & (df.comp == "cl").values).sum())}
    cand_pre = fit(X[tr], y[tr])
    P_inc = proba(X[te], inc["mean"], inc["scale"], inc["coef"], inc["intercept"])
    P_cpre = proba(X[te], cand_pre["mean"], cand_pre["scale"], cand_pre["coef"], cand_pre["intercept"])
    base = np.bincount(y[tr], minlength=3) / tr.sum()
    P_base = np.tile(base, (te.sum(), 1))
    d = nll(P_cpre, y[te]) - nll(P_inc, y[te])
    se = float(d.std(ddof=1) / np.sqrt(len(d)))
    ll_inc, ll_c, ll_b = float(nll(P_inc, y[te]).mean()), float(nll(P_cpre, y[te]).mean()), float(nll(P_base, y[te]).mean())
    entry["log_loss"] = {"current_weights": round(ll_inc, 4), "candidate_unseen": round(ll_c, 4), "base_rates": round(ll_b, 4),
                         "candidate_minus_current": round(float(d.mean()), 4), "allowed_worse_by": WORSE_MARGIN, "paired_se": round(se, 5)}
    # candidate on everything (what would be published)
    cand = fit(X, y)
    last = slice(-SANITY_N, None)
    P_new = proba(X[last], cand["mean"], cand["scale"], cand["coef"], cand["intercept"])
    P_old = proba(X[last], inc["mean"], inc["scale"], inc["coef"], inc["intercept"])
    mean_cls = P_new.mean(0); obs = np.bincount(y[last], minlength=3) / SANITY_N
    drift = float(np.abs(P_new - P_old).mean())
    entry["sanity"] = {"last_n": SANITY_N, "mean_probs": [round(float(v), 3) for v in mean_cls], "observed_rates": [round(float(v), 3) for v in obs],
                       "mean_abs_change_vs_current": round(drift, 4), "min_prob": round(float(P_new.min()), 4), "max_prob": round(float(P_new.max()), 4)}
    fails = []
    if not np.all(np.isfinite(P_new)): fails.append("non-finite probabilities")
    if np.abs(P_new.sum(1) - 1).max() > 1e-6: fails.append("probabilities do not sum to 1")
    if P_new.min() < 0.005 or P_new.max() > 0.995: fails.append("a probability is near 0 or 1")
    if np.abs(mean_cls - base).max() > 0.06: fails.append("class averages far from base rates (%s vs %s)" % (np.round(mean_cls, 3).tolist(), np.round(base, 3).tolist()))
    if float(d.mean()) > WORSE_MARGIN: fails.append("candidate worse than current on the unseen stretch by %.4f (limit %.3f)" % (float(d.mean()), WORSE_MARGIN))
    if ll_c >= ll_b: fails.append("candidate does not beat base rates on the unseen stretch")
    if drift > 0.03: fails.append("weights moved predictions too much in one day (%.3f)" % drift)
    if fails:
        entry["reasons"] = fails + ["kept the current model"]
        return finish(entry, push, dry)
    if drift < 1e-4:
        entry["reasons"] = ["all checks passed, but the retrained weights are identical to the current ones, nothing to swap"]
        return finish(entry, push, dry)
    if dry:
        entry["decision"] = "would-swap"; entry["reasons"] = ["all checks passed (dry run, nothing written)"]
        return finish(entry, push, dry)
    # swap, with rollback
    PREV_DIR.mkdir(exist_ok=True)
    shutil.copy2(W_PATH, PREV_DIR / "logreg_weights_cross.json")
    new = dict(inc); new.update(cand); new.update({"trained_until": entry["data_through"], "n_train": int(len(y)), "n_cross": int(ncl), "retrained_at": entry["at"]})
    tmp = W_PATH.with_suffix(".tmp"); tmp.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8"); os.replace(tmp, W_PATH)
    ok2, out = smoke_test()
    if not ok2:
        shutil.copy2(PREV_DIR / "logreg_weights_cross.json", W_PATH)
        entry["decision"] = "rolled-back"; entry["reasons"] = ["smoke test failed after the swap, restored the previous weights: " + out]
        return finish(entry, push, dry)
    entry["decision"] = "swapped"; entry["reasons"] = ["all checks passed"]
    return finish(entry, push, dry)


def finish(entry, push, dry):
    print(json.dumps(entry, ensure_ascii=False, indent=1))
    if dry:
        return entry
    write_log(entry)
    if push:
        env = git_env()
        run = lambda *a: subprocess.run(a, cwd=str(ROOT), env=env, capture_output=True, text=True)
        # إعادة بناء محاكاة الموسم (الترتيب المتوقع + عالم موازٍ) عشان الصفحات تفضل متحركة مع النتايج.
        # فشلها ما يوقفش الرتريين: بتتسجل في اللوج وبتتحاول تاني يوم.
        sim_files = []
        try:
            s = run(sys.executable, str(ROOT / "scripts" / "build_simulation.py"))
            if s.returncode == 0:
                sim_files = ["data/simulation.json", "data/parallel.json"]
            else:
                entry["simulation"] = "failed: " + (s.stderr or s.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["simulation"] = "failed: " + str(exc)[:200]
        # سجل الإسقاطات: بيتنشر مرة واحدة في الشهر لكل دوري، والسكربت نفسه بيمنع التكرار.
        led_files = []
        try:
            lg = run(sys.executable, str(ROOT / "scripts" / "record_ledger.py"), "publish-projection")
            if lg.returncode == 0:
                led_files = ["data/record_projection.json"]
                entry["ledger"] = (lg.stdout or "").strip().splitlines()
            else:
                entry["ledger"] = "failed: " + (lg.stderr or lg.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["ledger"] = "failed: " + str(exc)[:200]
        # تشكيلة الأسبوع: بتتبني مع الريترين اليومي، ولو فشلت ما توقفش الريترين.
        tw_file = []
        try:
            tw = run(sys.executable, str(ROOT / "scripts" / "build_team_of_week.py"))
            if tw.returncode == 0:
                tw_file = ["data/players/team_of_week.json"]
                entry["team_of_week"] = (tw.stdout or "").strip().splitlines()[:1]
            else:
                entry["team_of_week"] = "failed: " + (tw.stderr or tw.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["team_of_week"] = "failed: " + str(exc)[:200]
        # صور اللاعبين: كل اسم جديد على الموقع (تشكيلة جولة، أسبوع، موسم، جوايز) بيحاول يجيب صورته
        # من مقاله على ويكيبيديا. سقف لكل تشغيل عشان ليلة بطيئة ما توقفش الريترين، والباقي بيتكمّل بكرة.
        face_files = []
        try:
            fp = run(sys.executable, str(ROOT / "scripts" / "face_pipeline.py"),
                      "--max-new", os.environ.get("FACE_MAX_NEW", "30"),
                      "--max-seconds", os.environ.get("FACE_MAX_SECONDS", "240"))
            if fp.returncode == 0:
                face_files = ["data/players/faces.json", "data/players/face_cache.json",
                               "data/players/faces_residue.json"]
                entry["faces"] = (fp.stdout or "").strip().splitlines()[-1:]
            else:
                entry["faces"] = "failed: " + (fp.stderr or fp.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["faces"] = "failed: " + str(exc)[:200]
        # صور التشكيلة: لو التشكيلة اتغيرت لازم صور اللاعبين الجدد تتجاب أوتوماتيك، وإلا هيقعدوا initials.
        ph_files = []
        try:
            ph = run(sys.executable, str(ROOT / "scripts" / "build_tow_photos.py"))
            if ph.returncode == 0:
                if (ROOT / "data" / "players" / "tow_photos.json").exists():
                    ph_files = ["data/players/tow_photos.json"]
                entry["tow_photos"] = (ph.stdout or "").strip().splitlines()[-1:]
            else:
                entry["tow_photos"] = "failed: " + (ph.stderr or ph.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["tow_photos"] = "failed: " + str(exc)[:200]
        # جائزة الشهر: بتتحسب أول الشهر للشهر اللي خلص، وبتتكتب مع الريترين.
        aw_files = []
        try:
            aw = run(sys.executable, str(ROOT / "scripts" / "build_monthly_awards.py"))
            if aw.returncode == 0 and (ROOT / "data" / "players" / "monthly_awards.json").exists():
                aw_files = ["data/players/monthly_awards.json"]
                entry["monthly_awards"] = (aw.stdout or "").strip().splitlines()[-1:]
            else:
                entry["monthly_awards"] = "failed: " + (aw.stderr or aw.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["monthly_awards"] = "failed: " + str(exc)[:200]
        # صور فايزين جائزة الشهر: بتتجاب مع الريترين عشان الفايز الجديد ما يقعدش على الحروف الأولى.
        awp_files = []
        try:
            awp = run(sys.executable, str(ROOT / "scripts" / "build_award_photos.py"))
            if awp.returncode == 0 and (ROOT / "data" / "players" / "monthly_awards_photos.json").exists():
                awp_files = ["data/players/monthly_awards_photos.json"]
                entry["award_photos"] = (awp.stdout or "").strip().splitlines()[-1:]
            else:
                entry["award_photos"] = "failed: " + (awp.stderr or awp.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["award_photos"] = "failed: " + str(exc)[:200]
        # ماتشات جاية لكل دوري الموديل بيغطيه: /today و /week بيقروا data/record.json،
        # فلو السكربت ده ما اشتغلش الصفحتين بيرجعوا لدوريين بس. فشله ما يوقفش الريترين.
        fx_files = []
        try:
            fx = run(sys.executable, str(ROOT / "scripts" / "record_fixtures.py"), "--write")
            if fx.returncode == 0:
                fx_files = ["data/record.json"]
                entry["fixtures"] = (fx.stdout or "").strip().splitlines()[:1]
            else:
                entry["fixtures"] = "failed: " + (fx.stderr or fx.stdout or "")[-200:]
        except Exception as exc:  # noqa: BLE001
            entry["fixtures"] = "failed: " + str(exc)[:200]
        files = ["data/retrain_log.json"] + sim_files + led_files + tw_file + face_files + ph_files + aw_files + awp_files + fx_files + (["data/team_state.csv", "data/team_state_meta.json"] if (entry.get("domestic_state") or {}).get("status") == "updated" else []) + (["model/logreg_weights_cross.json", "model/previous/logreg_weights_cross.json"] if entry["decision"] == "swapped" else [])
        run("git", "add", *files)
        msg = "Retrain: %s (%s matches)%s" % (entry["decision"], entry.get("n_matches", "-"), "" if entry["decision"] == "swapped" else "")
        c = run("git", "commit", "-m", msg)
        r = run("git", "pull", "--rebase", "origin", "main")
        p = run("git", "push", "origin", "HEAD:main")
        entry["pushed"] = p.returncode == 0
        print("git:", c.returncode, r.returncode, p.returncode, (p.stderr or "")[-200:])
        if not entry["pushed"]:
            print("PUSH FAILED: the log/weights are only local. Needs a GitHub token with repo scope (env GH_TOKEN, or ~/.vault/github-*/password).")
            sys.exit(2)
    return entry


if __name__ == "__main__":
    main(push="--push" in sys.argv, dry="--dry" in sys.argv)
