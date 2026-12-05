# -*- coding: utf-8 -*-
"""Cross-competition (global) Elo vs per-league Elo. Harness only."""
import sys, re, glob, warnings
from pathlib import Path
from collections import defaultdict, deque
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/"scripts"))
from common import LEAGUES, EXTRA_LEAGUES, SEASONS, read_raw, read_extra
from cl_parse import parse, mapper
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
dom = dom.dropna(subset=["dt"]).drop_duplicates(["dt","HomeTeam","AwayTeam"]); dom = dom[dom.FTR.isin(list("HDA"))]
dom["comp"] = "dom"
known = defaultdict(set)
for r in dom.itertuples(): known[r.league].add(r.HomeTeam)
f = mapper(known)
cl = []; tot = 0
for p in sorted(glob.glob(str(ROOT/"data"/"raw_cl"/"*.txt"))):
    y = int(re.search(r"(\d{4})-", p).group(1))
    for d,a,ac,b,bc,x,z in parse(p, y):
        tot += 1; ma, mb = f(a,ac), f(b,bc)
        if ma and mb and ma[0] != mb[0] or (ma and mb and ma[0] == mb[0] and False):
            cl.append(dict(dt=pd.Timestamp(d), HomeTeam=ma[1], AwayTeam=mb[1], hl=ma[0], al=mb[0], FTHG=x, FTAG=z, FTR="H" if x>z else "A" if x<z else "D"))
cl = pd.DataFrame(cl); cl["league"] = cl.hl; cl["comp"] = "cl"
cl = cl[cl.dt >= "2016-03-01"]
print("european matches parsed:", tot, " both teams in our 20 leagues and different leagues:", len(cl))
dom["hl"] = dom.league; dom["al"] = dom.league
df = pd.concat([dom, cl], ignore_index=True).sort_values(["dt","comp"], kind="stable").reset_index(drop=True)
K, HA = 20.0, 60.0
eloL = defaultdict(lambda: 1500.0); eloG = defaultdict(lambda: 1500.0)
last5 = defaultdict(lambda: deque(maxlen=5)); homeL = defaultdict(lambda: deque(maxlen=3)); awayL = defaultdict(lambda: deque(maxlen=3))
LG = sorted(set(dom.league)); R = []
pts = lambda a, b: 3 if a > b else 1 if a == b else 0
fm = lambda q, i, d: float(np.mean([x[i] for x in q])) if q else d
exp_ = lambda a, b: 1/(1+10**(-((a+HA)-b)/400))
for r in df.itertuples():
    h, a = (r.hl, r.HomeTeam), (r.al, r.AwayTeam)
    form = [fm(last5[h],0,1.3), fm(last5[h],1,1.3), fm(last5[h],2,1.3), fm(last5[a],0,1.3), fm(last5[a],1,1.3), fm(last5[a],2,1.3), fm(homeL[h],0,1.4), fm(awayL[a],0,1.1)]
    oh = [1.0 if r.league == l else 0.0 for l in LG]
    el, eg = (eloL[h], eloL[a]), (eloG[h], eloG[a])
    R.append([el[0], el[1], el[0]-el[1], exp_(*el)] + form + oh + [eg[0], eg[1], eg[0]-eg[1], exp_(*eg)])
    gh, ga = int(r.FTHG), int(r.FTAG); s = 1.0 if gh > ga else .5 if gh == ga else 0.0
    e = exp_(*eg); eloG[h] += K*(s-e); eloG[a] -= K*(s-e)
    if r.comp == "dom":
        e = exp_(*el); eloL[h] += K*(s-e); eloL[a] -= K*(s-e)
        last5[h].append((pts(gh,ga),gh,ga)); last5[a].append((pts(ga,gh),ga,gh)); homeL[h].append((pts(gh,ga),)); awayL[a].append((pts(ga,gh),))
R = np.array(R); n_o = len(LG); nf = 8
Xloc = R[:, :4 + nf + n_o]; Xglob = np.column_stack([R[:, 4:4+nf+n_o] , R[:, 4+nf+n_o:]])
y = df.FTR.map({"H":0,"D":1,"A":2}).values; dt = df.dt.values; ISDOM = (df.comp == "dom").values; ISCL = ~ISDOM
def ll(P, y): return float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))
def br(P, y): return float(np.mean(np.sum((P - np.eye(3)[y])**2, axis=1)))
def acc(P, y): return float(np.mean(P.argmax(1) == y))
def walk(X, trmask):
    out = np.full((len(df),3), np.nan)
    for m in pd.period_range("2023-08", df.dt.max(), freq="M"):
        st, en = m.start_time, (m+1).start_time
        tr = (dt < np.datetime64(st)) & trmask; te = (dt >= np.datetime64(st)) & (dt < np.datetime64(en))
        if te.sum() == 0: continue
        mu, sd = X[tr].mean(0), X[tr].std(0); sd[sd==0] = 1
        out[te] = LogisticRegression(C=1.0, max_iter=1000).fit((X[tr]-mu)/sd, y[tr]).predict_proba((X[te]-mu)/sd)
    return out
res = {"current (per-league Elo, train domestic)": walk(Xloc, ISDOM),
       "global Elo (CL-linked), train domestic": walk(Xglob, ISDOM),
       "global Elo (CL-linked), train domestic+CL": walk(Xglob, np.ones(len(df), bool))}
base = res["current (per-league Elo, train domestic)"]
def table(mask, title):
    print("\n==", title, "n =", int(mask.sum()))
    print(pd.DataFrame([dict(model=k, acc=round(acc(P[mask],y[mask]),4), logloss=round(ll(P[mask],y[mask]),4), brier=round(br(P[mask],y[mask]),4)) for k,P in res.items()]).to_string(index=False))
    rng = np.random.default_rng(0)
    for k in list(res)[1:]:
        d = -np.log(res[k][mask][np.arange(mask.sum()), y[mask]]) + np.log(base[mask][np.arange(mask.sum()), y[mask]]); b = [rng.choice(d, len(d)).mean() for _ in range(2000)]
        print("  paired logloss diff vs current, %-42s %+.5f CI [%+.5f, %+.5f]" % (k, d.mean(), np.percentile(b,2.5), np.percentile(b,97.5)))
T0 = np.datetime64("2025-07-01")
table(ISDOM & (dt >= T0), "domestic TEST 2025-07.. (the same matches)")
table(ISCL & (dt >= T0), "cross-border matches, TEST 2025-07..")
table(ISCL & (dt >= np.datetime64("2023-08-01")), "cross-border matches, walk-forward 2023-08..")
print("\nCL matches by season in data:", df[ISCL].dt.dt.year.value_counts().sort_index().to_dict())
print("global Elo spread: top league-mean ratings"); 
g = pd.Series({k: v for k, v in eloG.items()}); lm = g.groupby(level=0).mean().sort_values(ascending=False); print(lm.round(0).to_dict())
