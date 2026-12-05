# -*- coding: utf-8 -*-
"""Walk-forward evaluation + calibration. Read-only: changes nothing live."""
import sys, json, warnings
from pathlib import Path
from collections import defaultdict, deque
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.isotonic import IsotonicRegression
from scipy.optimize import minimize_scalar
warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from common import LEAGUES, EXTRA_LEAGUES, SEASONS, read_raw, read_extra, LEAGUE_NAMES

frames = []
import pandas as _pd
for lg in LEAGUES:
    for s in SEASONS:
        p = ROOT/"data"/"raw"/f"{lg}_{s}.csv"
        if not p.exists() or p.stat().st_size < 2000: continue
        d = _pd.read_csv(p, encoding="utf-8-sig", usecols=lambda c: c in ["Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR","HS","AS","HST","AST"])
        d["league"] = lg; frames.append(d)
for c in EXTRA_LEAGUES:
    d = read_extra(c)
    if d is not None: frames.append(d)
df = pd.concat(frames, ignore_index=True)
for c in ["HS","AS","HST","AST"]:
    if c not in df.columns: df[c] = np.nan
df = df[["Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR","league","HS","AS","HST","AST"]]
df = df.dropna(subset=["Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR"])
df["dt"] = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce", format="mixed")
df = df.dropna(subset=["dt"]).drop_duplicates(["dt","HomeTeam","AwayTeam"]).sort_values("dt").reset_index(drop=True)
df = df[df.FTR.isin(list("HDA"))]
print("matches", len(df), df.dt.min().date(), df.dt.max().date())

K, HA = 20.0, 60.0
elo = defaultdict(lambda: 1500.0); last5 = defaultdict(lambda: deque(maxlen=5))
homeL = defaultdict(lambda: deque(maxlen=3)); awayL = defaultdict(lambda: deque(maxlen=3))
LG = sorted(set(df.league)); rows = []; srows = []
shot5 = defaultdict(lambda: deque(maxlen=5))
XGW_ON, XGW_OFF = 0.30, 0.03  # fixed a priori, not tuned
def pts(gf, ga): return 3 if gf > ga else 1 if gf == ga else 0
def fm(q, i, default): return float(np.mean([x[i] for x in q])) if q else default
for r in df.itertuples():
    h, a = (r.league, r.HomeTeam), (r.league, r.AwayTeam)
    eh, ea = elo[h], elo[a]
    f = [eh, ea, eh-ea, 1/(1+10**(-((eh+HA)-ea)/400)),
         fm(last5[h],0,1.3), fm(last5[h],1,1.3), fm(last5[h],2,1.3),
         fm(last5[a],0,1.3), fm(last5[a],1,1.3), fm(last5[a],2,1.3),
         fm(homeL[h],0,1.4), fm(awayL[a],0,1.1)] + [1.0 if r.league == l else 0.0 for l in LG]
    rows.append(f)
    def sf(q):
        if not q: return [np.nan]*7
        a = np.array(q, dtype=float); sh, so, sa, sao = a[:,0].mean(), a[:,1].mean(), a[:,2].mean(), a[:,3].mean()
        xg = (XGW_ON*a[:,1] + XGW_OFF*(a[:,0]-a[:,1])).mean(); xga = (XGW_ON*a[:,3] + XGW_OFF*(a[:,2]-a[:,3])).mean()
        return [sh, so, so/sh if sh>0 else np.nan, sa, sao, xg, xga]
    srows.append(sf(shot5[h]) + sf(shot5[a]))
    gh, ga = int(r.FTHG), int(r.FTAG)
    e = 1/(1+10**(-((eh+HA)-ea)/400)); s = 1.0 if gh > ga else .5 if gh == ga else 0.0
    elo[h] = eh + K*(s-e); elo[a] = ea - K*(s-e)
    if not any(pd.isna(v) for v in (r.HS, r.AS, r.HST, r.AST)):
        shot5[h].append((r.HS, r.HST, r.AS, r.AST)); shot5[a].append((r.AS, r.AST, r.HS, r.HST))
    last5[h].append((pts(gh,ga),gh,ga)); last5[a].append((pts(ga,gh),ga,gh))
    homeL[h].append((pts(gh,ga),)); awayL[a].append((pts(ga,gh),))
XS = np.array(srows); HASS = ~np.isnan(XS).any(1); X0 = np.array(rows); X = X0; y = df.FTR.map({"H":0,"D":1,"A":2}).values; dt = df.dt.values; lgs = df.league.values
Y1 = np.eye(3)[y]
def ll(P, y): return float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))
def br(P, y): return float(np.mean(np.sum((P - np.eye(3)[y])**2, axis=1)))
def acc(P, y): return float(np.mean(P.argmax(1) == y))


def walk(Xm, label):
    out = np.full((len(df),3), np.nan)
    for m in pd.period_range(pd.Timestamp("2023-08-01"), df.dt.max(), freq="M"):
        st, en = m.start_time, (m+1).start_time
        tr = dt < np.datetime64(st); te = (dt >= np.datetime64(st)) & (dt < np.datetime64(en))
        if te.sum()==0: continue
        Xt = Xm[tr]; mu = np.nanmean(Xt,0); sd = np.nanstd(Xt,0); sd[(sd==0)|np.isnan(sd)] = 1
        f = lambda A: np.where(np.isnan(A), mu, A)
        clf = LogisticRegression(C=1.0, max_iter=1000).fit((f(Xt)-mu)/sd, y[tr])
        out[te] = clf.predict_proba((f(Xm[te])-mu)/sd)
    return out
TEST = (dt >= np.datetime64("2025-07-01")); 
base = walk(X0, "base")
# shot feature sets: [home: sh, sot, acc, sha, shaot, xg, xga] + [away: same]
idx = lambda names: [i for i,n in enumerate(["h_sh","h_sot","h_acc","h_sha","h_shaot","h_xg","h_xga","a_sh","a_sot","a_acc","a_sha","a_shaot","a_xg","a_xga"]) if n in names]
vol = ["h_sh","h_sot","h_sha","h_shaot","a_sh","a_sot","a_sha","a_shaot"]
ratio = ["h_acc","a_acc"]
xgp = ["h_xg","h_xga","a_xg","a_xga"]
sets = {"shot volume+SOT (for/against)": vol, "+ accuracy/SOT ratio": vol+ratio, "xG proxy only": xgp, "all shot features": vol+ratio+xgp}
res = {"current (no shots)": base}
for k,v in sets.items():
    res[k] = walk(np.column_stack([X0, XS[:, idx(v)]]), k)
ev = ~np.isnan(base[:,0])
def tab(mask, title):
    print("\n==", title, "n =", int(mask.sum()))
    rowsT = []
    for k,P in res.items():
        rowsT.append(dict(model=k, acc=round(acc(P[mask],y[mask]),4), logloss=round(ll(P[mask],y[mask]),4), brier=round(br(P[mask],y[mask]),4)))
    print(pd.DataFrame(rowsT).to_string(index=False))
tab(TEST & ev, "TEST 2025-07.., all 20 leagues (shot features missing -> train-mean imputed in the 10 leagues w/o shots)")
shotL = TEST & ev & HASS
tab(shotL, "TEST 2025-07.., only matches with rolling shot data available (main leagues)")
print("share of test with shot data:", round(float((TEST&ev&HASS).sum()/(TEST&ev).sum()),3))
# paired bootstrap on log-loss difference, all-features vs base, main-league test
k = "all shot features"; m = shotL
d = -np.log(res[k][m][np.arange(m.sum()), y[m]]) + np.log(base[m][np.arange(m.sum()), y[m]])
rng = np.random.default_rng(0); bs = [rng.choice(d, len(d)).mean() for _ in range(2000)]
print("paired logloss diff (shots - base) mean %.5f, 95%% CI [%.5f, %.5f]" % (d.mean(), np.percentile(bs,2.5), np.percentile(bs,97.5)))
for k in ["xG proxy only","shot volume+SOT (for/against)"]:
    d = -np.log(res[k][m][np.arange(m.sum()), y[m]]) + np.log(base[m][np.arange(m.sum()), y[m]]); bs=[rng.choice(d,len(d)).mean() for _ in range(2000)]
    print(k, "diff %.5f CI [%.5f, %.5f]" % (d.mean(), np.percentile(bs,2.5), np.percentile(bs,97.5)))
# per-league on main leagues
print("\nper league (test, main leagues): n, ll base, ll all-shots")
for l in LEAGUES:
    mm = shotL & (lgs==l)
    if mm.sum(): print(l, int(mm.sum()), round(ll(base[mm],y[mm]),4), round(ll(res["all shot features"][mm],y[mm]),4))
