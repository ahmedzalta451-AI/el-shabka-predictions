# -*- coding: utf-8 -*-
"""
scripts/build_simulation.py - محاكاة باقي الموسم 1000 مرة لكل دوري -> data/simulation.json
المصدر: نتايج الموسم الحالي من football-data.co.uk (mmz4281/2627/<league>.csv).
الماتشات الباقية = كل (مضيف, ضيف) لسه ما اتلعبتش (الدوري دور كامل ذهاب وإياب)، فالقايمة كاملة ومظبوطة.
الاحتمالات من نفس الموديل (Predictor). أي دوري القايمة بتاعته مش كاملة بيتخطى.
التشغيل:  python scripts/build_simulation.py
"""
import csv, io, json, sys, urllib.request
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from predictor import Predictor  # noqa: E402

SEASON = "2627"
N_SIMS = 1000
# كود: (اسم عربي، عدد الفرق، عدد اللي بيهبطوا مباشرة)
LEAGUES = {
    "E0": ("الدوري الإنجليزي", 20, 3), "SP1": ("الدوري الإسباني", 20, 3),
    "D1": ("الدوري الألماني", 18, 2), "I1": ("الدوري الإيطالي", 20, 3),
    "F1": ("الدوري الفرنسي", 18, 2), "N1": ("الدوري الهولندي", 18, 2),
    "P1": ("الدوري البرتغالي", 18, 2), "T1": ("الدوري التركي", 18, 3),
    "G1": ("الدوري اليوناني", 14, 0),
}
SKIP_NOTE = {"G1": "الدوري اليوناني بيتقسم لمجموعات بعد دور الذهاب فمفيش جدول كامل ثابت"}
P = Predictor()
rng = np.random.default_rng(2026)


def fetch(lg):
    url = f"https://football-data.co.uk/mmz4281/{SEASON}/{lg}.csv"
    raw = urllib.request.urlopen(url, timeout=30).read().decode("utf-8-sig", "replace")
    return [r for r in csv.DictReader(io.StringIO(raw)) if r.get("FTR") and r.get("HomeTeam")], url


out = {"generated": date.today().isoformat(), "sims": N_SIMS, "season": "2026/27",
       "source": "football-data.co.uk (نتايج الموسم) + موديل الشبكة (Elo)", "leagues": [], "skipped": []}
for lg, (name, n_teams, n_rel) in LEAGUES.items():
    if lg in SKIP_NOTE:
        out["skipped"].append({"code": lg, "name": name, "reason": SKIP_NOTE[lg]}); continue
    try:
        rows, url = fetch(lg)
    except Exception as e:  # noqa: BLE001
        out["skipped"].append({"code": lg, "name": name, "reason": f"مقدرناش نجيب البيانات ({e})"}); continue
    teams = sorted({r["HomeTeam"] for r in rows} | {r["AwayTeam"] for r in rows})
    played = {(r["HomeTeam"], r["AwayTeam"]) for r in rows}
    res = {t: P.resolve(t) for t in teams}
    problems = []
    if len(teams) != n_teams: problems.append(f"عدد الفرق {len(teams)} بدل {n_teams}")
    if len(played) != len(rows): problems.append("ماتشات مكررة")
    if [t for t, v in res.items() if v is None]: problems.append("فرق مش في الموديل")
    if problems:
        out["skipped"].append({"code": lg, "name": name, "reason": "، ".join(problems)}); continue
    idx = {t: i for i, t in enumerate(teams)}
    pts = np.zeros(n_teams); gd = np.zeros(n_teams); pl = np.zeros(n_teams, int)
    last = ""
    for r in rows:
        h, a, hg, ag = idx[r["HomeTeam"]], idx[r["AwayTeam"]], int(r["FTHG"]), int(r["FTAG"])
        pl[h] += 1; pl[a] += 1; gd[h] += hg - ag; gd[a] += ag - hg
        if hg > ag: pts[h] += 3
        elif hg < ag: pts[a] += 3
        else: pts[h] += 1; pts[a] += 1
    rem = [(h, a) for h in teams for a in teams if h != a and (h, a) not in played]
    assert len(rem) + len(played) == n_teams * (n_teams - 1)
    probs = np.array([P.proba(P.features_for(res[h], res[a])) for h, a in rem])   # أعمدة: H, D, A (حسب CLASSES)
    from predictor import CLASSES
    order = [CLASSES.index(c) for c in ("H", "D", "A")]
    probs = probs[:, order]
    hi = np.array([idx[h] for h, a in rem]); ai = np.array([idx[a] for h, a in rem])
    u = rng.random((N_SIMS, len(rem)))
    outc = np.where(u < probs[:, 0], 0, np.where(u < probs[:, 0] + probs[:, 1], 1, 2))   # 0=H 1=D 2=A
    margin = 1 + rng.geometric(0.6, size=outc.shape) - 1
    P_ = np.tile(pts, (N_SIMS, 1)); G_ = np.tile(gd, (N_SIMS, 1))
    for k in range(len(rem)):
        o = outc[:, k]; m = margin[:, k]
        P_[:, hi[k]] += np.where(o == 0, 3, np.where(o == 1, 1, 0))
        P_[:, ai[k]] += np.where(o == 2, 3, np.where(o == 1, 1, 0))
        G_[:, hi[k]] += np.where(o == 0, m, np.where(o == 2, -m, 0))
        G_[:, ai[k]] += np.where(o == 2, m, np.where(o == 0, -m, 0))
    score = P_ * 10000 + G_ * 10 + rng.random(P_.shape)       # النقاط، بعدين فرق الأهداف، بعدين قرعة
    rank = (-score).argsort(axis=1).argsort(axis=1)            # 0 = الأول
    title = (rank == 0).mean(0) * 100
    top4 = (rank < 4).mean(0) * 100
    rel = (rank >= n_teams - n_rel).mean(0) * 100 if n_rel else np.zeros(n_teams)
    # فحص منطقي
    assert abs(title.sum() - 100) < 1e-6 and abs(top4.sum() - 400) < 1e-6 and abs(rel.sum() - 100 * n_rel) < 1e-6
    exp_pts = P_.mean(0)
    t_out = [{"team": t, "played": int(pl[idx[t]]), "pts": int(pts[idx[t]]), "gd": int(gd[idx[t]]),
              "exp_pts": round(float(exp_pts[idx[t]]), 1), "title": round(float(title[idx[t]]), 1),
              "top4": round(float(top4[idx[t]]), 1), "rel": round(float(rel[idx[t]]), 1)} for t in teams]
    t_out.sort(key=lambda x: (-x["title"], -x["top4"], -x["exp_pts"]))
    dates = []
    for r in rows:
        try:
            d, m, y = r["Date"].split("/"); y = int(y) + (2000 if int(y) < 100 else 0)
            dates.append(f"{y:04d}-{int(m):02d}-{int(d):02d}")
        except ValueError: pass
    out["leagues"].append({"code": lg, "name": name, "relegation_spots": n_rel, "played_matches": len(rows),
                           "remaining_matches": len(rem), "results_through": max(dates), "source_url": url,
                           "teams": t_out})
    print(lg, name, "played", len(rows), "left", len(rem), "through", max(dates), "leader", t_out[0]["team"], t_out[0]["title"])
(ROOT / "data" / "simulation.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print("skipped:", [(s["code"], s["reason"]) for s in out["skipped"]])
