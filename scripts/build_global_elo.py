# -*- coding: utf-8 -*-
"""Builds data/global_elo.json and model/logreg_weights_cross.json.
Inputs (local, not shipped): data/raw/*.csv (football-data.co.uk), data/raw_cl/*.txt (openfootball, CC0)."""
import sys, re, glob, json
from pathlib import Path
from collections import defaultdict, deque
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/"scripts"))
from common import LEAGUES, EXTRA_LEAGUES, SEASONS, read_raw, read_extra
from cl_parse import parse, mapper
import global_elo as G
frames = []
for lg in LEAGUES:
    for s in SEASONS:
        d = read_raw(lg, s)
        if d is not None: frames.append(d)
for c in EXTRA_LEAGUES:
    d = read_extra(c)
    if d is not None: frames.append(d)
dom = pd.concat(frames, ignore_index=True)[["Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR","league"]].dropna()
dom["dt"] = pd.to_datetime(dom["Date"], dayfirst=True, errors="coerce", format="mixed")
dom = dom.dropna(subset=["dt"]).drop_duplicates(["dt","HomeTeam","AwayTeam"]); dom = dom[dom.FTR.isin(list("HDA"))].copy()
dom["comp"] = "dom"; dom["hl"] = dom.league; dom["al"] = dom.league
known = defaultdict(set)
for r in dom.itertuples(): known[r.league].add(r.HomeTeam)
f = mapper(known); cl = []
for p in sorted(glob.glob(str(ROOT/"data"/"raw_cl"/"*.txt"))):
    y = int(re.search(r"(\d{4})-", p).group(1))
    for d, a, ac, b, bc, x, z in parse(p, y):
        ma, mb = f(a, ac), f(b, bc)
        if ma and mb and ma[0] != mb[0]:
            cl.append(dict(dt=pd.Timestamp(d), HomeTeam=ma[1], AwayTeam=mb[1], hl=ma[0], al=mb[0], FTHG=x, FTAG=z, FTR="H" if x>z else "A" if x<z else "D", league=ma[0], comp="cl"))
# openfootball has no 2026-27 file yet: fill 2026-07-01 .. today from ESPN (same feed the live refresh uses)
import predictor as _pred
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
_P = _pred.Predictor(); _lg = lambda t: _P.state.loc[t, "league"]
_days = [date(2026, 7, 1) + timedelta(days=i) for i in range((date.today() - date(2026, 7, 1)).days + 1)]
with ThreadPoolExecutor(8) as ex:
    _res = [(c, d, ex.submit(G._espn, c, d)) for c in G.ESPN_COMPS for d in _days]
    _ev = [e for c, d, f in _res for e in f.result()]
_seen = set(); n_espn = 0
for d, h, a, hg, ag in _ev:
    h, a = _P.resolve(h), _P.resolve(a)
    if not h or not a or _lg(h) == _lg(a): continue
    k = (d, h, a)
    if k in _seen: continue
    _seen.add(k); n_espn += 1
    cl.append(dict(dt=pd.Timestamp(d), HomeTeam=h, AwayTeam=a, hl=_lg(h), al=_lg(a), FTHG=hg, FTAG=ag, FTR="H" if hg>ag else "A" if hg<ag else "D", league=_lg(h), comp="cl"))
print("ESPN 2026-27 cross matches added:", n_espn)
cl = pd.DataFrame(cl); cl = cl[cl.dt >= "2016-03-01"]
df = pd.concat([dom, cl], ignore_index=True).sort_values(["dt","comp"], kind="stable").reset_index(drop=True)
W = json.load(open(ROOT/"model"/"logreg_weights.json")); FEATS = W["features"]
ratings = {}; last5 = defaultdict(lambda: deque(maxlen=5)); homeL = defaultdict(lambda: deque(maxlen=3)); awayL = defaultdict(lambda: deque(maxlen=3))
pts = lambda a, b: 3 if a > b else 1 if a == b else 0
fm = lambda q, i, d: float(np.mean([x[i] for x in q])) if q else d
rows = []; ys = []
for r in df.itertuples():
    h, a = (r.hl, r.HomeTeam), (r.al, r.AwayTeam); rh, ra = ratings.get(r.HomeTeam, 1500.0), ratings.get(r.AwayTeam, 1500.0)
    row = {"elo_home": rh, "elo_away": ra, "elo_diff": rh-ra, "elo_exp_home": G.expected(rh, ra),
           "form5_pts_home": fm(last5[h],0,1.3), "form5_gf_home": fm(last5[h],1,1.3), "form5_ga_home": fm(last5[h],2,1.3),
           "form5_pts_away": fm(last5[a],0,1.3), "form5_gf_away": fm(last5[a],1,1.3), "form5_ga_away": fm(last5[a],2,1.3),
           "home3_pts_home": fm(homeL[h],0,1.4), "away3_pts_away": fm(awayL[a],0,1.1), "rest_home": 5, "rest_away": 5, "match_no_home": 15}
    for lg in set(EXTRA_LEAGUES) | set(LEAGUES): row["lg_"+lg] = 1.0 if r.league == lg else 0.0
    rows.append([row[k] for k in FEATS]); ys.append({"H":0,"D":1,"A":2}[r.FTR])
    gh, ga = int(r.FTHG), int(r.FTAG)
    G.apply_match(ratings, r.HomeTeam, r.AwayTeam, gh, ga)
    if r.comp == "dom":
        last5[h].append((pts(gh,ga),gh,ga)); last5[a].append((pts(ga,gh),ga,gh)); homeL[h].append((pts(gh,ga),)); awayL[a].append((pts(ga,gh),))
X = np.array(rows); y = np.array(ys)
mu = X.mean(0); sd = X.std(0); sd[sd < 1e-9] = 1.0
clf = LogisticRegression(C=1.0, max_iter=2000).fit((X-mu)/sd, y)
last = df.dt.max().date().isoformat()
out = dict(W); out.update({"coef": clf.coef_.tolist(), "intercept": clf.intercept_.tolist(), "mean": mu.tolist(), "scale": sd.tolist(),
        "model": "global-elo v2: trained on domestic + CL/EL matches, global rating scale", "trained_until": last, "n_train": int(len(y)), "n_cross": int(len(cl))})
(ROOT/"model"/"logreg_weights_cross.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
st = pd.read_csv(ROOT/"data"/"team_state.csv"); inn = [t for t in st.team if t in ratings]
print("team_state teams with a global rating:", len(inn), "of", len(st))
print("correlation with old per-league Elo:", round(float(np.corrcoef([ratings[t] for t in inn], st.set_index("team").loc[inn, "elo"])[0,1]), 3))
ap = df[df.dt >= (df.dt.max() - pd.Timedelta(days=21))]
applied = ["%s|%s|%s" % (r.dt.date().isoformat(), r.HomeTeam, r.AwayTeam) for r in ap.itertuples()]
js = {"version": 2, "scale": "global", "k": G.K, "home_adv": G.HOME_ADV, "as_of": last, "n_matches": int(len(df)), "n_cross": int(len(cl)),
      "ratings": {t: round(v, 2) for t, v in ratings.items() if t in set(st.team)}, "applied": applied}
(ROOT/"data"/"global_elo.json").write_text(json.dumps(js, ensure_ascii=False), encoding="utf-8")
print("built through", last, "matches", len(df), "cross", len(cl), "teams rated", len(js["ratings"]))
