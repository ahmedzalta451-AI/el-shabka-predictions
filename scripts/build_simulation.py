# -*- coding: utf-8 -*-
"""
scripts/build_simulation.py - محاكاة باقي الموسم 1000 مرة لكل دوري -> data/simulation.json
المصدر: نتايج الموسم الحالي من football-data.co.uk (mmz4281/2627/<league>.csv).
الماتشات الباقية = كل (مضيف, ضيف) لسه ما اتلعبتش (الدوري دور كامل ذهاب وإياب)، فالقايمة كاملة ومظبوطة.
الاحتمالات من نفس الموديل (Predictor). أي دوري القايمة بتاعته مش كاملة بيتخطى.
التشغيل:  python scripts/build_simulation.py
"""
import copy, csv, io, json, sys, urllib.request, zlib
from datetime import date, timedelta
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


def simulate(pts, gd, probs, hi, ai, rng):
    """نفس المحاكاة بالظبط. بترجّع نقاط كل محاكاة وترتيب كل فريق (0 = الأول)."""
    n_teams = len(pts)
    u = rng.random((N_SIMS, len(hi)))
    outc = np.where(u < probs[:, 0], 0, np.where(u < probs[:, 0] + probs[:, 1], 1, 2))   # 0=H 1=D 2=A
    margin = 1 + rng.geometric(0.6, size=outc.shape) - 1
    P_ = np.tile(pts, (N_SIMS, 1)); G_ = np.tile(gd, (N_SIMS, 1))
    for k in range(len(hi)):
        o = outc[:, k]; m = margin[:, k]
        P_[:, hi[k]] += np.where(o == 0, 3, np.where(o == 1, 1, 0))
        P_[:, ai[k]] += np.where(o == 2, 3, np.where(o == 1, 1, 0))
        G_[:, hi[k]] += np.where(o == 0, m, np.where(o == 2, -m, 0))
        G_[:, ai[k]] += np.where(o == 2, m, np.where(o == 0, -m, 0))
    score = P_ * 10000 + G_ * 10 + rng.random(P_.shape)       # النقاط، بعدين فرق الأهداف، بعدين قرعة
    rank = (-score).argsort(axis=1).argsort(axis=1)            # 0 = الأول
    return P_, rank


def fetch(lg):
    url = f"https://football-data.co.uk/mmz4281/{SEASON}/{lg}.csv"
    raw = urllib.request.urlopen(url, timeout=30).read().decode("utf-8-sig", "replace")
    return [r for r in csv.DictReader(io.StringIO(raw)) if r.get("FTR") and r.get("HomeTeam")], url


PINNED = [("SP1", "2026-12-02", "Barcelona", "Ath Madrid")]   # الحلقة 1 من سلسلة عالم موازٍ: لازم تفضل في الصفحة
# أسماء العرض في صفحة عالم موازٍ بس: الأندية اللي اسم الداتا بتاعها مش الاسم المعروف. الباقي بيفضل زي ما هو.
DISPLAY = {
    "Man City": "Manchester City", "Man United": "Manchester United", "Nott'm Forest": "Nottingham Forest", "Hull": "Hull City",
    "Ath Madrid": "Atlético Madrid", "Ath Bilbao": "Athletic Bilbao", "Celta": "Celta Vigo", "Espanol": "Espanyol",
    "La Coruna": "Deportivo La Coruña", "Malaga": "Málaga", "Alaves": "Alavés", "Sociedad": "Real Sociedad",
    "Vallecano": "Rayo Vallecano", "Betis": "Real Betis", "Santander": "Racing Santander",
    "Ein Frankfurt": "Eintracht Frankfurt", "FC Koln": "FC Köln", "M'gladbach": "Borussia M'gladbach", "Leverkusen": "Bayer Leverkusen",
    "Hamburg": "Hamburger SV", "Elversberg": "SV Elversberg", "Mainz": "Mainz 05",
    "Milan": "AC Milan", "Paris SG": "Paris Saint-Germain",
    "For Sittard": "Fortuna Sittard", "Nijmegen": "NEC Nijmegen", "Zwolle": "PEC Zwolle", "Den Haag": "ADO Den Haag", "PSV Eindhoven": "PSV",
    "Sp Lisbon": "Sporting CP", "Sp Braga": "Sporting Braga", "Guimaraes": "Vitória Guimarães", "Academico Viseu": "Académico Viseu",
    "Famalicao": "Famalicão", "Maritimo": "Marítimo", "Estrela": "Estrela da Amadora",
    "Buyuksehyr": "İstanbul Başakşehir", "Besiktas": "Beşiktaş", "Fenerbahce": "Fenerbahçe", "Gaziantep": "Gaziantep FK",
    "Genclerbirligi": "Gençlerbirliği", "Goztep": "Göztepe", "Kasimpasa": "Kasımpaşa", "Eyupspor": "Eyüpspor", "Corum": "Çorum FK",
    "Rizespor": "Çaykur Rizespor",
}
dn = lambda t: DISPLAY.get(t, t)
WINDOW_DAYS = 14        # السيناريوهات المرشحة = ماتشات آخر أسبوعين في كل دوري
MAX_SCEN = 9
cands = []
POS = lambda a, g: sorted(range(len(a)), key=lambda i: (-a[i], -g[i]))   # الترتيب: النقاط ثم فرق الأهداف


def iso(d):
    dd, mm, yy = d.split("/"); yy = int(yy) + (2000 if int(yy) < 100 else 0)
    return f"{yy:04d}-{int(mm):02d}-{int(dd):02d}"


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
    state0 = copy.deepcopy(rng.bit_generator.state)   # حالة العشوائية قبل المحاكاة: السيناريوهات بتبدأ منها بالظبط
    P_, rank = simulate(pts, gd, probs, hi, ai, rng)
    title = (rank == 0).mean(0) * 100
    top4 = (rank < 4).mean(0) * 100
    rel = (rank >= n_teams - n_rel).mean(0) * 100 if n_rel else np.zeros(n_teams)
    # فحص منطقي
    assert abs(title.sum() - 100) < 1e-6 and abs(top4.sum() - 400) < 1e-6 and abs(rel.sum() - 100 * n_rel) < 1e-6
    exp_pts = P_.mean(0)
    exp_rank = rank.mean(0) + 1
    rank_std = rank.std(0)
    pts_lo = np.percentile(P_, 10, axis=0)
    pts_hi = np.percentile(P_, 90, axis=0)
    # صعوبة الباقي: متوسط احتمال إن الفريق ميكسبش في ماتشاته الباقية (0-100). كل ما تكبر، الجدول أصعب.
    hard = np.zeros(n_teams); nrem = np.zeros(n_teams)
    for k in range(len(hi)):
        hard[hi[k]] += (1 - probs[k, 0]) * 100; nrem[hi[k]] += 1
        hard[ai[k]] += (1 - probs[k, 2]) * 100; nrem[ai[k]] += 1
    rem_hard = np.where(nrem > 0, hard / np.maximum(nrem, 1), 0)
    t_out = [{"team": t, "played": int(pl[idx[t]]), "pts": int(pts[idx[t]]), "gd": int(gd[idx[t]]),
              "exp_pts": round(float(exp_pts[idx[t]]), 1),
              "exp_pts_p10": round(float(pts_lo[idx[t]])), "exp_pts_p90": round(float(pts_hi[idx[t]])),
              "exp_rank": round(float(exp_rank[idx[t]]), 1), "rank_std": round(float(rank_std[idx[t]]), 2),
              "rem_hard": round(float(rem_hard[idx[t]]), 1), "rem_n": int(nrem[idx[t]]),
              "title": round(float(title[idx[t]]), 1),
              "top4": round(float(top4[idx[t]]), 1), "rel": round(float(rel[idx[t]]), 1)} for t in teams]
    t_out.sort(key=lambda x: (-x["title"], -x["top4"], -x["exp_pts"]))
    dates = []
    for r in rows:
        try:
            d, m, y = r["Date"].split("/"); y = int(y) + (2000 if int(y) < 100 else 0)
            dates.append(f"{y:04d}-{int(m):02d}-{int(d):02d}")
        except ValueError: pass
    # ---- عالم موازٍ: نعكس نتيجة ماتش اتلعب ونشغّل نفس المحاكاة من نفس نقطة العشوائية، فالفرق الوحيد هو النتيجة ----
    cut = (date.fromisoformat(max(dates)) - timedelta(days=WINDOW_DAYS)).isoformat()
    pos0 = POS(pts, gd); rk0 = {i: k for k, i in enumerate(pos0)}
    for r in rows:
        try: d_iso = iso(r["Date"])
        except ValueError: continue
        hg, ag = int(r["FTHG"]), int(r["FTAG"])
        pinned = (lg, d_iso, r["HomeTeam"], r["AwayTeam"]) in PINNED
        if hg == ag or (d_iso < cut and not pinned): continue      # التعادل مفيهوش "عكس" واضح فمش بنعكسه
        h, a = idx[r["HomeTeam"]], idx[r["AwayTeam"]]
        pts2, gd2 = pts.copy(), gd.copy()
        w, l, wg, lg_ = (h, a, hg, ag) if hg > ag else (a, h, ag, hg)       # الكسبان والخسران بالنتيجة الحقيقية
        pts2[w] -= 3; pts2[l] += 3                                          # بعد العكس: الخسران هو اللي بيكسب
        gd2[w] -= 2 * (wg - lg_); gd2[l] += 2 * (wg - lg_)
        r2 = np.random.default_rng(); r2.bit_generator.state = copy.deepcopy(state0)
        P2, rank2 = simulate(pts2, gd2, probs, hi, ai, r2)
        title2 = (rank2 == 0).mean(0) * 100
        rel2 = (rank2 >= n_teams - n_rel).mean(0) * 100 if n_rel else np.zeros(n_teams)
        pos1 = POS(pts2, gd2); rk1 = {i: k for k, i in enumerate(pos1)}
        moved = [i for i in range(n_teams) if rk0[i] != rk1[i]]
        zone0 = {i for i in range(n_teams) if n_rel and rk0[i] >= n_teams - n_rel}
        zone1 = {i for i in range(n_teams) if n_rel and rk1[i] >= n_teams - n_rel}
        # الصفوف اللي بتحكي القصة الأول: ماتش العكس، بعدين اللي دخل/خرج من الهبوط أو بدّل القمة، بعدين أكتر الفرق حركة (لحد 5 صفوف)
        story = [h, a] + [i for i in sorted(zone0 ^ zone1, key=lambda i: rk1[i])] + \
                [i for i in (pos0[0], pos1[0]) if pos0[0] != pos1[0]]
        shown = []
        for i in story:
            if i not in shown: shown.append(i)
        rest = sorted((i for i in moved if i not in shown), key=lambda i: (-abs(rk0[i] - rk1[i]), rk1[i]))
        shown += rest[:max(0, 5 - len(shown))]
        hidden_moved = len([i for i in moved if i not in shown])
        top3 = sorted(range(n_teams), key=lambda i: -max(title[i], title2[i]))[:3]
        top3 = sorted(top3, key=lambda i: -title[i])
        it = int(np.abs(title2 - title).argmax()); ir = int(np.abs(rel2 - rel).argmax())
        if abs(title2[it] - title[it]) >= abs(rel2[ir] - rel[ir]):
            move = {"kind": "title", "team": teams[it], "before": round(float(title[it]), 1), "after": round(float(title2[it]), 1)}
        else:
            move = {"kind": "rel", "team": teams[ir], "before": round(float(rel[ir]), 1), "after": round(float(rel2[ir]), 1)}
        tmove = {"kind": "title", "team": teams[it], "before": round(float(title[it]), 1), "after": round(float(title2[it]), 1)}
        cands.append({
            "pinned": pinned, "move": move, "title_move": tmove, "id": f"{lg}-{d_iso.replace('-', '')}-{zlib.crc32((r['HomeTeam'] + '|' + r['AwayTeam']).encode()):08x}", "league": lg, "league_name": name, "date": d_iso, "home": r["HomeTeam"], "away": r["AwayTeam"],
            "real": [hg, ag], "flipped": [ag, hg], "n_moved": len(moved),
            "leader_before": teams[pos0[0]], "leader_after": teams[pos1[0]],
            "favourite_before": teams[int(title.argmax())], "favourite_after": teams[int(title2.argmax())],
            "zone_in": sorted(teams[i] for i in zone1 - zone0), "zone_out": sorted(teams[i] for i in zone0 - zone1),
            "d_title": float(np.abs(title2 - title).max()), "d_rel": float(np.abs(rel2 - rel).max()),
            "hidden_moved": hidden_moved, "remaining": len(rem), "sims": N_SIMS, "relegation_spots": n_rel,
            "table": [{"team": teams[i], "rank_before": rk0[i] + 1, "rank_after": rk1[i] + 1,
                       "pts_before": int(pts[i]), "pts_after": int(pts2[i]), "moved": rk0[i] != rk1[i],
                       "zone_before": i in zone0, "zone_after": i in zone1,
                       "in_match": i in (h, a), "entered_zone": i in zone1 - zone0, "left_zone": i in zone0 - zone1} for i in shown],
            "title": [{"team": teams[i], "before": round(float(title[i]), 1), "after": round(float(title2[i]), 1)} for i in top3],
            "rel": [{"team": teams[i], "before": round(float(rel[i]), 1), "after": round(float(rel2[i]), 1)}
                    for i in sorted(range(n_teams), key=lambda i: -max(rel[i], rel2[i]))[:3]] if n_rel else [],
        })
    out["leagues"].append({"code": lg, "name": name, "relegation_spots": n_rel, "played_matches": len(rows),
                           "remaining_matches": len(rem), "results_through": max(dates), "source_url": url,
                           "teams": t_out})
    print(lg, name, "played", len(rows), "left", len(rem), "through", max(dates), "leader", t_out[0]["team"], t_out[0]["title"])
def kind_of(c):
    if c["favourite_before"] != c["favourite_after"] or c["leader_before"] != c["leader_after"]: return "leader"
    if c["zone_in"] or c["zone_out"]: return "relegation"
    if c["d_title"] < 1.0 and c["d_rel"] < 2.0: return "nothing"
    return "swing"


for c in cands: c["kind"] = kind_of(c)
impact = lambda c: (c["d_title"] + c["d_rel"] + c["n_moved"])
swing = lambda c: max(c["d_title"], c["d_rel"])
by_swing = sorted(cands, key=lambda c: -swing(c))
ranking = by_swing[:5]                       # الترتيب: أكبر تأثير بين كل السيناريوهات اللي اتحسبت (مش كل ماتش في الموسم)
ranking_title = sorted(cands, key=lambda c: -c["d_title"])[:3]      # ترتيب تاني: أكبر تغيّر في حظوظ اللقب بس
chosen = [c for c in cands if c["pinned"]]
for c in ranking + ranking_title:
    if c not in chosen: chosen.append(c)
def take(pred, key):
    if any(pred(c) for c in chosen): return           # النوع ده ظاهر بالفعل
    pool = [c for c in cands if c not in chosen and pred(c)]
    if pool and len(chosen) < MAX_SCEN: chosen.append(sorted(pool, key=key)[0])
take(lambda c: c["kind"] == "leader", lambda c: -impact(c))
take(lambda c: c["kind"] == "relegation", lambda c: -impact(c))
take(lambda c: c["kind"] == "nothing", lambda c: (impact(c), c["league"]))   # الأكتر "مفيش حاجة اتغيرت"
for _ in range(MAX_SCEN):
    if len(chosen) >= MAX_SCEN: break
    used = {c["league"] for c in chosen}
    pool = [c for c in cands if c not in chosen and c["kind"] in ("swing", "leader", "relegation") and impact(c) > 0]
    pool.sort(key=lambda c: (c["league"] in used, -impact(c)))
    if not pool: break
    chosen.append(pool[0])
chosen.sort(key=lambda c: (not c["pinned"], -swing(c)))
par = {"generated": out["generated"], "sims": N_SIMS, "season": out["season"], "seed": 2026,
       "note": "كل سيناريو بيعكس نتيجة ماتش اتلعب فعلاً ويشغّل نفس محاكاة الموسم بنفس العشوائية، فالفرق الوحيد هو النتيجة. تقييمات الموديل (Elo) ما بتتعدلش.",
       "computed": len(cands), "window_days": WINDOW_DAYS, "ranking": [c["id"] for c in ranking], "ranking_title": [c["id"] for c in ranking_title],
       "scenarios": [{k: v for k, v in c.items() if k not in ("pinned",)} | {"episode": 1 if c["pinned"] else None} for c in chosen]}
def _dn(c):
    c = copy.deepcopy(c)
    for k in ("home", "away", "leader_before", "leader_after", "favourite_before", "favourite_after"): c[k] = dn(c[k])
    for k in ("zone_in", "zone_out"): c[k] = [dn(t) for t in c[k]]
    c["move"]["team"] = dn(c["move"]["team"]); c["title_move"]["team"] = dn(c["title_move"]["team"])
    for k in ("table", "title", "rel"):
        for r in c[k]: r["team"] = dn(r["team"])
    return c
par["scenarios"] = [_dn(c) for c in par["scenarios"]]
(ROOT / "data" / "parallel.json").write_text(json.dumps(par, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
for c in chosen: print("scenario", c["kind"], c["league"], c["date"], c["home"], c["real"], c["away"], "dT=%.1f dR=%.1f moved=%d" % (c["d_title"], c["d_rel"], c["n_moved"]))

(ROOT / "data" / "simulation.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print("skipped:", [(s["code"], s["reason"]) for s in out["skipped"]])
