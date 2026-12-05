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
CORE = set(LEAGUES) | set(EXTRA_LEAGUES)
import common as _c
for c in ["ARG","BRA","USA","MEX","JPN","CHN"]:
    pth = ROOT/"data"/"raw_extra2"/f"new_{c}.csv"
    if not pth.exists(): continue
    d = pd.read_csv(pth, encoding="utf-8-sig", low_memory=False).rename(columns={"Home":"HomeTeam","Away":"AwayTeam","HG":"FTHG","AG":"FTAG","Res":"FTR"})
    ss = d["Season"].astype(str).str.extract(r"(\d{4})")[0].astype(float)
    d = d[ss >= 2016].copy(); d["league"] = c
    frames.append(d[["Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR","league"]])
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
LG = sorted(set(df.league)); rows = []; prior = []; cnt = defaultdict(int); srows = []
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
    rows.append(f); prior.append(min(cnt[h], cnt[a])); cnt[h]+=1; cnt[a]+=1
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
XS = np.array(srows); HASS = ~np.isnan(XS).any(1); X0 = np.array(rows); X = X0; PRIOR = np.array(prior); ISCORE = np.isin(df.league.values, list(CORE - set()) ) & ~np.isin(df.league.values, ['ARG','BRA','USA','MEX','JPN','CHN']); y = df.FTR.map({"H":0,"D":1,"A":2}).values; dt = df.dt.values; lgs = df.league.values
Y1 = np.eye(3)[y]
def ll(P, y): return float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))
def br(P, y): return float(np.mean(np.sum((P - np.eye(3)[y])**2, axis=1)))
def acc(P, y): return float(np.mean(P.argmax(1) == y))



def walk(Xm, trmask):
    out = np.full((len(df),3), np.nan)
    for m in pd.period_range(pd.Timestamp("2023-08-01"), df.dt.max(), freq="M"):
        st, en = m.start_time, (m+1).start_time
        tr = (dt < np.datetime64(st)) & trmask; te = (dt >= np.datetime64(st)) & (dt < np.datetime64(en)) & ISCORE
        if te.sum()==0: continue
        Xt = Xm[tr]; mu = np.nanmean(Xt,0); sd = np.nanstd(Xt,0); sd[(sd==0)|np.isnan(sd)] = 1
        f = lambda A: np.where(np.isnan(A), mu, A)
        clf = LogisticRegression(C=1.0, max_iter=1000).fit((f(Xt)-mu)/sd, y[tr])
        out[te] = clf.predict_proba((f(Xm[te])-mu)/sd)
    return out
TEST = (dt >= np.datetime64("2025-07-01")) & ISCORE
print("new leagues matches:", int((~ISCORE).sum()), " core:", int(ISCORE.sum()))
sh_idx = [0,1,3,4,7,8,10,11,2,9,5,6,12,13]
Xshots = np.column_stack([X0, XS[:, sh_idx]])
res = {}
res["current (core 20 leagues, no shots)"] = walk(X0, ISCORE)
res["+ shots (core only)"] = walk(Xshots, ISCORE)
res["+ breadth (6 more leagues in training)"] = walk(X0, np.ones(len(df),bool))
res["+ shots + breadth"] = walk(Xshots, np.ones(len(df),bool))
ev = TEST & ~np.isnan(res["current (core 20 leagues, no shots)"][:,0])
print("test n", int(ev.sum()))
rowsT=[]
for k,P in res.items(): rowsT.append(dict(model=k, acc=round(acc(P[ev],y[ev]),4), logloss=round(ll(P[ev],y[ev]),4), brier=round(br(P[ev],y[ev]),4)))
print(pd.DataFrame(rowsT).to_string(index=False))
base = res["current (core 20 leagues, no shots)"]
rng = np.random.default_rng(0)
for k in list(res)[1:]:
    d = -np.log(res[k][ev][np.arange(ev.sum()), y[ev]]) + np.log(base[ev][np.arange(ev.sum()), y[ev]]); bs=[rng.choice(d,len(d)).mean() for _ in range(2000)]
    print("paired logloss diff vs current: %-42s %.5f CI [%.5f, %.5f]" % (k, d.mean(), np.percentile(bs,2.5), np.percentile(bs,97.5)))
# thin coverage: fewest prior matches in data of either team
print("\nthin coverage (min prior matches of the two teams in our data), test slice: bucket n | ll current, shots, breadth, both")
for lo,hi in [(0,15),(15,40),(40,100),(100,10000)]:
    m = ev & (PRIOR>=lo) & (PRIOR<hi)
    if m.sum()==0: continue
    print("prior %d-%d n=%d |" % (lo,hi,m.sum()), " ".join("%.4f" % ll(P[m],y[m]) for P in res.values()))
# thin-league view: leagues with fewest matches in training
print("\nper league test: n | current, +breadth")
for l in sorted(set(df.league[ISCORE])):
    m = ev & (lgs==l)
    if m.sum()>=100: print(l, int(m.sum()), round(ll(base[m],y[m]),4), round(ll(res["+ breadth (6 more leagues in training)"][m],y[m]),4))
print("teams in test with <40 prior matches:", len(set(zip(lgs[ev&(PRIOR<40)], df.HomeTeam.values[ev&(PRIOR<40)]))))
