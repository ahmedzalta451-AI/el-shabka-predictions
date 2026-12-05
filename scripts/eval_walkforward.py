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
for lg in LEAGUES:
    for s in SEASONS:
        d = read_raw(lg, s)
        if d is not None: frames.append(d)
for c in EXTRA_LEAGUES:
    d = read_extra(c)
    if d is not None: frames.append(d)
df = pd.concat(frames, ignore_index=True)
df = df[["Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR","league"]].dropna()
df["dt"] = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce", format="mixed")
df = df.dropna(subset=["dt"]).drop_duplicates(["dt","HomeTeam","AwayTeam"]).sort_values("dt").reset_index(drop=True)
df = df[df.FTR.isin(list("HDA"))]
print("matches", len(df), df.dt.min().date(), df.dt.max().date())

K, HA = 20.0, 60.0
elo = defaultdict(lambda: 1500.0); last5 = defaultdict(lambda: deque(maxlen=5))
homeL = defaultdict(lambda: deque(maxlen=3)); awayL = defaultdict(lambda: deque(maxlen=3))
LG = sorted(set(df.league)); rows = []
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
    gh, ga = int(r.FTHG), int(r.FTAG)
    e = 1/(1+10**(-((eh+HA)-ea)/400)); s = 1.0 if gh > ga else .5 if gh == ga else 0.0
    elo[h] = eh + K*(s-e); elo[a] = ea - K*(s-e)
    last5[h].append((pts(gh,ga),gh,ga)); last5[a].append((pts(ga,gh),ga,gh))
    homeL[h].append((pts(gh,ga),)); awayL[a].append((pts(ga,gh),))
X = np.array(rows); y = df.FTR.map({"H":0,"D":1,"A":2}).values; dt = df.dt.values; lgs = df.league.values
Y1 = np.eye(3)[y]
def ll(P, y): return float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))
def br(P, y): return float(np.mean(np.sum((P - np.eye(3)[y])**2, axis=1)))
def acc(P, y): return float(np.mean(P.argmax(1) == y))

# ---- walk-forward, retrain monthly on all earlier data
EVAL_START = pd.Timestamp("2023-08-01")
months = pd.period_range(EVAL_START, df.dt.max(), freq="M")
raw = np.full((len(df),3), np.nan); freq_p = np.full((len(df),3), np.nan); home_p = np.zeros((len(df),3))
for m in months:
    s, e = m.start_time, (m+1).start_time
    tr = dt < np.datetime64(s); te = (dt >= np.datetime64(s)) & (dt < np.datetime64(e))
    if te.sum() == 0: continue
    mu, sd = X[tr].mean(0), X[tr].std(0); sd[sd==0] = 1
    clf = LogisticRegression(C=1.0, max_iter=500).fit((X[tr]-mu)/sd, y[tr])
    raw[te] = clf.predict_proba((X[te]-mu)/sd)
    fr = np.bincount(y[tr], minlength=3)/tr.sum(); freq_p[te] = fr
home_p[:,0] = 1
ev = ~np.isnan(raw[:,0])
CAL = ev & (dt < np.datetime64("2025-07-01")); TEST = ev & (dt >= np.datetime64("2025-07-01"))
print("eval n", ev.sum(), "cal-slice n", CAL.sum(), "test-slice n", TEST.sum())

# ---- calibrators fitted on CAL slice only
def temp_apply(P, T): z = np.log(np.clip(P,1e-12,1))/T; z -= z.max(1,keepdims=True); e = np.exp(z); return e/e.sum(1,keepdims=True)
T = minimize_scalar(lambda t: ll(temp_apply(raw[CAL], t), y[CAL]), bounds=(0.5,2.0), method="bounded").x
iso = [IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(raw[CAL][:,k], Y1[CAL][:,k]) for k in range(3)]
def iso_apply(P):
    Q = np.column_stack([iso[k].predict(P[:,k]) for k in range(3)]) + 1e-6
    return Q/Q.sum(1,keepdims=True)
# choose winner by log loss on a time-split INSIDE the cal slice (fit on first 2/3, score on last 1/3)
cidx = np.where(CAL)[0]; cut = cidx[int(len(cidx)*2/3)]
c1 = CAL & (np.arange(len(df)) < cut); c2 = CAL & (np.arange(len(df)) >= cut)
T1 = minimize_scalar(lambda t: ll(temp_apply(raw[c1], t), y[c1]), bounds=(0.5,2.0), method="bounded").x
iso1 = [IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(raw[c1][:,k], Y1[c1][:,k]) for k in range(3)]
def iso1_apply(P):
    Q = np.column_stack([iso1[k].predict(P[:,k]) for k in range(3)]) + 1e-6
    return Q/Q.sum(1,keepdims=True)
ll_t, ll_i = ll(temp_apply(raw[c2],T1), y[c2]), ll(iso1_apply(raw[c2]), y[c2])
print("inner selection (cal slice tail): raw %.4f temp %.4f iso %.4f  T=%.3f" % (ll(raw[c2],y[c2]), ll_t, ll_i, T1))
win = "temperature" if ll_t <= ll_i else "isotonic"
cal = temp_apply(raw, T) if win == "temperature" else iso_apply(raw)
print("winner", win, "T_full", round(T,3))

def row(name, P, m):
    return dict(model=name, n=int(m.sum()), acc=round(acc(P[m],y[m]),4), logloss=round(ll(P[m],y[m]),4) if P is not None else None, brier=round(br(P[m],y[m]),4))
out = {}
for label, m in [("all_eval_2023-08..", ev), ("test_2025-07..", TEST)]:
    out[label] = [row("current model (walk-forward)", raw, m), row("calibrated (%s)"%win, cal, m),
        row("baseline: training freq", freq_p, m)]
    hb = dict(model="baseline: always home", n=int(m.sum()), acc=round(float((y[m]==0).mean()),4), logloss=None, brier=round(br(home_p[m],y[m]),4))
    out[label].append(hb)
for k,v in out.items():
    print("\n==", k); print(pd.DataFrame(v).to_string(index=False))

# ---- calibration curve by decile of predicted prob (all 3 outcome probs pooled), TEST slice
def curve(P, m, nb=10):
    p = P[m].ravel(); o = Y1[m].ravel(); qs = np.quantile(p, np.linspace(0,1,nb+1)); qs[-1]+=1e-9
    res = []
    for i in range(nb):
        k = (p>=qs[i])&(p<qs[i+1]); res.append((round(p[k].min(),3), round(p[k].max(),3), int(k.sum()), round(p[k].mean(),3), round(o[k].mean(),3)))
    return res
for nm,P in [("raw",raw),("calibrated",cal)]:
    print("\ncalibration deciles (pooled H/D/A probs), TEST slice, %s: [lo, hi, n, predicted, actual]" % nm)
    for r_ in curve(P, TEST): print(r_)
# per-outcome mean predicted vs actual
for nm,P in [("raw",raw),("cal",cal)]:
    print(nm, "mean pred H/D/A", P[TEST].mean(0).round(3), "actual", Y1[TEST].mean(0).round(3))
# ---- per league (TEST slice and eval)
print("\nper league, eval 2023-08.. : league n acc ll_raw ll_cal ll_freq")
for l in LG:
    m = ev & (lgs==l)
    if m.sum()<30: continue
    print(l, int(m.sum()), round(acc(raw[m],y[m]),3), round(ll(raw[m],y[m]),4), round(ll(cal[m],y[m]),4), round(ll(freq_p[m],y[m]),4), "(cal part of cal-slice)")
print("\nper league, TEST slice only")
for l in LG:
    m = TEST & (lgs==l)
    if m.sum()<30: print(l, int(m.sum()), "too few"); continue
    print(l, int(m.sum()), round(acc(raw[m],y[m]),3), round(ll(raw[m],y[m]),4), round(ll(cal[m],y[m]),4), round(ll(freq_p[m],y[m]),4))
# ---- deployed model on matches after its trained_until (true OOS), reference
w = json.load(open(ROOT/"model/logreg_weights.json"))
print("deployed trained_until 2026-11-30; matches after:", int((dt>np.datetime64("2026-11-30")).sum()))
