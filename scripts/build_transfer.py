# -*- coding: utf-8 -*-
"""scripts/build_transfer.py — سوق الانتقالات: نسبة إن اللاعب يفضل ونسبة كل نادي يروحه.

الأربع اللي بنى عليها المستخدم القرار:
  ١. الدقايق: نسبة الماتشات اللي بدأها في فريقه الموسم ده (من ماتشاتنا إحنا).
  ٢. طول العقد: كام شهر فاضل في عقده (من لقطة Transfermarkt، بتاريخ مكتوب في الملف).
  ٣. السن.
  ٤. زحمة المركز: كام زميل في نفس المركز بيلعب بانتظام.

الأوزان ثابتة ومكتوبة، مش متدرّبة على البيانات، ومفيش أي أودز سوق.
كل نادي بيظهر كوجهة لما يكون فيه فراغ حقيقي في مركزه، مش لمجرد إنه كبير.
"""
import datetime as dt
import json
import math
import unicodedata
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "transfer.json")
TM = os.path.expanduser("~/pd/tm.duckdb")
SNAP = dt.date(2025, 7, 1)          # تاريخ لقطة Transfermarkt (آخر موسم في الملف)
TODAY = dt.date(2026, 12, 5)
BIG5 = {"GB1": "eng.1", "ES1": "esp.1", "IT1": "ita.1", "L1": "ger.1", "FR1": "fra.1"}
AR = {"eng.1": "الدوري الإنجليزي", "esp.1": "الدوري الإسباني", "ita.1": "الدوري الإيطالي",
      "ger.1": "الدوري الألماني", "fra.1": "الدوري الفرنسي"}
GROUPS = {"Goalkeeper": "GK", "Defender": "DF", "Midfield": "MF", "Attack": "FW"}

W = {"minutes": 1.15, "contract": 1.30, "age": 0.55, "depth": 1.00, "news": 0.0}
BASE = -0.35
SCALE = 2.2   # الأوزان نسبية؛ بنقسم على رقم ثابت عشان التوزيع يفضل معقول مش متحشر على ٠ أو ١


MODEL_VERSION = "fit9w-2026-12-05"


def sig(x):
    return 1.0 / (1.0 + math.exp(-x))


def months_left(d):
    """شهور فاضلة في العقد. عقد تاريخه فات = حالة غير معروفة مش «بينتهي»:
    اللقطة قديمة وممكن يكون جدّد، و«صفر شهر» أقوى إشارة في الموديل فمينفعش
    تكون هي الإجابة على اللاعب اللي إحنا أقل واحد متأكدين منه."""
    if not d:
        return None
    days = (d.date() - TODAY).days
    if days <= 0:
        return None
    return days / 30.44


def age_of(d):
    if not d:
        return None
    return (TODAY - d.date()).days / 365.25


def main():
    import duckdb
    con = duckdb.connect(TM, read_only=True)
    season = con.execute("select max(last_season) from players").fetchone()[0]
    rows = con.execute("""
        select player_id, name, current_club_id, current_club_name, current_club_domestic_competition_id,
               position, sub_position, date_of_birth, contract_expiration_date, market_value_in_eur
        from players
        where last_season = ? and current_club_domestic_competition_id in ('GB1','ES1','IT1','L1','FR1')
    """, [season]).fetchall()
    clubs = {r[0]: {"name": r[1], "comp": r[2], "squad": r[3], "value": r[4] or 0}
             for r in con.execute("select club_id, name, domestic_competition_id, squad_size, total_market_value from clubs").fetchall()}

    # النادي الحالي من ماتشاتنا إحنا (تشكيلات ESPN): آخر ماتش ظهر فيها اللاعب.
    # لقطة Transfermarkt بتتجمد في يوليو، فالنادي فيها بيفضل قديم لحد ما اللاعب
    # يظهر في تشكيلة فريقه الجديد عندنا.
    def _toks(x):
        x = unicodedata.normalize("NFKD", str(x or "")).encode("ascii", "ignore").decode().lower()
        return {w for w in x.split() if w not in {"afc", "as", "fc", "cf", "sc", "ac", "club", "de", "the"}}

    _sm = json.load(open(os.path.join(ROOT, "data", "players", "season_matches.json"), encoding="utf-8"))
    latest_team = {}
    for _mid, _m in (_sm.get("matches") or {}).items():
        _d = _m.get("date") or ""
        for _p in _m.get("players") or []:
            _cur = latest_team.get(_p[0])
            if _cur is None or _d >= _cur[0]:
                latest_team[_p[0]] = (_d, _p[1], _m.get("league"))

    _club_list = [(cid, info["name"], info["comp"]) for cid, info in clubs.items()]
    def match_club(team):
        """أقرب نادي في Transfermarkt لاسم فريق من ماتشاتنا."""
        tt = _toks(team)
        if not tt:
            return None
        best, score, tie = None, 0.0, False
        for cid, cname2, comp2 in _club_list:
            ct = _toks(cname2)
            if not ct:
                continue
            sc = len(tt & ct) / len(tt | ct)      # تشابه جاكارد: بيفرّق «باريس» عن «باريس سان جيرمان»
            if sc > score + 1e-9:
                best, score, tie = cid, sc, False
            elif abs(sc - score) <= 1e-9 and sc > 0:
                tie = True
        if best is None or score < 0.5 or tie:
            return None                            # مش متأكد → منغيّرش النادي
        return best

    # الموديل المركّب على تاريخ الانتقالات (scripts/fit_transfer_model.py)
    fit_path = os.path.join(ROOT, "data", "transfer_model_fit.json")
    FIT = json.load(open(fit_path, encoding="utf-8")) if os.path.exists(fit_path) else None
    if FIT:
        COEF = FIT["coefficients_standardized"]
        MU, SD = FIT["means"], FIT["scales"]
        B0 = FIT["recalibrated_intercept"]          # معدّل على نسبة النافذة الأخيرة

    # دقايق اللاعبين في الموسم الحالي من TM (نفس تعريف الموديل)
    tm_min = {}
    tm_games = {}
    try:
        q = """
        select a.player_id, sum(a.minutes_played) as mins, count(*) as games,
               avg(a.minutes_played) as avg_min
        from appearances a
        where a.date >= '2025-07-01' and a.date <= '%s'
          and a.competition_id in ('GB1','ES1','IT1','L1','FR1')
        group by 1
        """ % TODAY.isoformat()
        for pid, mins, games, avg_min in con.execute(q).fetchall():
            tm_min[pid] = {"mins": mins or 0, "games": games or 0, "avg": avg_min or 0.0}
        q2 = """
        select club_id, count(*) from (
            select home_club_id as club_id, game_id from games
            where date >= '2025-07-01' and date <= '%s' and competition_id in ('GB1','ES1','IT1','L1','FR1')
            union all
            select away_club_id, game_id from games
            where date >= '2025-07-01' and date <= '%s' and competition_id in ('GB1','ES1','IT1','L1','FR1')
        ) group by 1
        """ % (TODAY.isoformat(), TODAY.isoformat())
        for cid, n in con.execute(q2).fetchall():
            tm_games[cid] = n
    except Exception as exc:
        print("tm minutes unavailable:", exc)

    # متوسط دقايق آخر ١٠ ماتشات لكل لاعب
    tm_last10 = {}
    try:
        q3 = """
        select player_id, avg(minutes_played) from (
            select a.player_id, a.minutes_played,
                   row_number() over (partition by a.player_id order by a.date desc) as rn
            from appearances a
            where a.date <= '%s' and a.competition_id in ('GB1','ES1','IT1','L1','FR1')
        ) t where rn <= 10 group by 1
        """ % TODAY.isoformat()
        tm_last10 = {pid: v for pid, v in con.execute(q3).fetchall()}
    except Exception:
        pass

    # القيمة السوقية قبل ١٢ شهر
    mv12 = {}
    try:
        q4 = """
        select distinct on (player_id) player_id, market_value_in_eur from player_valuations
        where date <= ('%s'::date - interval 12 month) order by player_id, date desc
        """ % TODAY.isoformat()
        mv12 = {pid: v for pid, v in con.execute(q4).fetchall()}
    except Exception:
        pass

    # ماتشاتنا: بدايات كل لاعب وعدد ماتشات فريقه
    sm = json.load(open(os.path.join(ROOT, "data", "players", "season_matches.json"), encoding="utf-8"))
    starts, team_games, team_pos = {}, {}, {}
    for mid, m in (sm.get("matches") or {}).items():
        lg = m.get("league")
        if lg not in AR:
            continue
        for side in ("home", "away"):
            t = m.get(side)
            if t:
                team_games[t] = team_games.get(t, 0) + 1
        for p in m.get("players") or []:
            name, team, pos, started = p[0], p[1], p[2], bool(p[3])
            if started:
                starts[name] = starts.get(name, 0) + 1
            team_pos.setdefault(team, {}).setdefault(pos, set()).add(name)

    # القيمة السوقية من آخر صف مؤرّخ في player_valuations، مش العمود المجمّد
    # في جدول players (اللي متجمّد في يوليو ٢٠٢٦).
    try:
        q5 = """
        select distinct on (player_id) player_id, market_value_in_eur, date
        from player_valuations order by player_id, date desc
        """
        val_latest = {pid: (mv2, d2) for pid, mv2, d2 in con.execute(q5).fetchall()}
    except Exception as exc:
        print("valuations unavailable:", exc)
        val_latest = {}
    mv_as_of = max((v[1] for v in val_latest.values()), default=None)
    rows = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8],
             (val_latest.get(r[0]) or (r[9], None))[0]) for r in rows]

    # متوسط قيمة كل نادي من كل لاعبيه (مش من المفلترين بس) - عشان حجم النادي يبان صح
    all_avg = {}
    for r in rows:
        if r[9]:
            all_avg.setdefault(r[2], []).append(r[9])
    club_avg_all = {c: sum(v) / len(v) for c, v in all_avg.items() if v}

    players = []
    for pid, name, cid, cname, comp, pos, sub, dob, ced, mv in rows:
        g = GROUPS.get(pos)
        if not g:
            continue
        # النادي اللي اللاعب بيلعب فيه فعلاً دلوقتي (من ماتشاتنا)، مش نادي اللقطة
        club_source, club_as_of = "tm_snapshot", None
        _hit = latest_team.get(name)
        if _hit and not (_toks(cname) & _toks(_hit[1])):
            _cid2 = match_club(_hit[1])
            if _cid2:
                cname, cid = clubs[_cid2]["name"], _cid2
                comp = clubs[_cid2]["comp"] if clubs[_cid2]["comp"] in BIG5 else {
                    "eng.1": "GB1", "esp.1": "ES1", "ita.1": "IT1", "fra.1": "L1", "ger.1": "DE1"}.get(_hit[2], comp)
                club_source, club_as_of = "espn_lineups", _hit[0]
        games = team_games.get(cname, 0)
        if games < 6:                      # فريقنا مالوش ماتشات كفاية → مانقدرش نحكم
            continue
        st = starts.get(name, 0)
        if (mv or 0) < 8_000_000 or st < 1:   # لاعب له قيمة سوقية حقيقية وشارك فعلاً
            continue
        share = st / games
        ml = months_left(ced)
        age = age_of(dob)
        # زحمة المركز: كام زميل في نفس المجموعة بدأ نص ماتشات فريقه على الأقل
        mates = 0
        for other in team_pos.get(cname, {}).get(g, set()):
            if other != name and starts.get(other, 0) / games >= 0.5:
                mates += 1
        # الأربع حاجات الخام. العقد المجهول بياخد وسيط اللي عقودهم معروفة
        # (مش صفر ولا رقم مخترع)، والثقة بتنزل في مكان تاني.
        f_minutes = 0.55 - share
        f_contract = (18.0 - ml) / 12.0 if ml is not None else None
        f_age = (27.5 - age) / 5.0 if age is not None else 0.0
        f_depth = min(mates, 4) - 1.4
        players.append({"pid": pid, "name": name, "club": cname, "club_id": cid, "league": BIG5[comp],
                        "league_ar": AR[BIG5[comp]], "pos": g, "sub": sub, "age": round(age, 1) if age else None,
                        "starts": st, "team_games": games, "share": round(share, 3),
                        "contract": ced.date().isoformat() if ced else None,
                        "contract_status": ("unknown_expired" if (ced and ced.date() <= TODAY)
                                            else ("known" if ced else "unknown")),
                        "months_left": round(ml, 1) if ml is not None else None,
                        "mates": mates, "mv": mv, "p_leave": 0.0,
                        "club_source": club_source, "club_as_of": club_as_of,
                        "_f": (f_minutes, f_contract, f_age, f_depth)})

    # كل حاجة من الأربعة بتتقاس بالنسبة لمجموعة اللاعبين نفسها (انحراف معياري)،
    # وبعدين بتتوزن بالأوزان المنشورة وتتحول لنسبة. كده مفيش حد بيقف على سقف ثابت
    # والناس اللي ظروفهم مختلفة بيطلعوا بأرقام مختلفة.
    known_c = [pl["_f"][1] for pl in players if pl["_f"][1] is not None]
    med_c = sorted(known_c)[len(known_c) // 2] if known_c else 0.0
    for pl in players:
        f = list(pl["_f"])
        if f[1] is None:
            f[1] = med_c
        pl["_f"] = tuple(f)

    # النتيجة من الموديل المركّب: كل ميزة متوحّدة بوسطها وانحرافها من التدريب،
    # والإنترسبت معدّل على نسبة النافذة الأخيرة. مفيش أرضية بترفع نسبة.
    for pl in players:
        f = pl["_f"]
        mins = tm_min.get(pl["pid"]) or {}
        club_games = tm_games.get(pl["club_id"]) or 0
        share_min = (mins.get("mins", 0) / (club_games * 90.0)) if club_games else None
        if share_min is None:
            share_min = pl["share"]
        avg10 = tm_last10.get(pl["pid"])
        trend = ((avg10 - mins.get("avg", 0)) / 90.0) if (avg10 is not None and mins) else 0.0
        mv_now = pl["mv"] or 0
        mv_old = mv12.get(pl["pid"])
        mv_chg = math.log(mv_now / max(mv_old, 1)) if mv_old else 0.0
        lvl = math.log(mv_now / max(club_avg_all.get(pl["club_id"]) or mv_now, 1))
        feats = {"minutes_share": min(share_min, 1.2), "age": pl["age"] or 26.0,
                 "mates": pl["mates"], "mv_change_12m": mv_chg,
                 "minutes_trend": trend, "level_vs_club": lvl}
        pl["model_features"] = {k: round(v, 4) for k, v in feats.items()}
        if FIT:
            z = B0 + sum(COEF[k] * (feats[k] - MU[k]) / SD[k] for k in COEF)
            pl["p_leave"] = min(0.95, max(0.02, sig(z)))
            pl["model_version"] = MODEL_VERSION
        else:
            pl["p_leave"] = min(0.95, max(0.02, sig(-0.35)))
        pl.pop("_f", None)

    # فراغ كل نادي في كل مركز: متوسط (١ - نصيب البدايات) لأصحاب المركز
    need = {}
    for cid, info in clubs.items():
        need[cid] = {}
    for pl in players:
        cid = pl["club_id"]
        need.setdefault(cid, {}).setdefault(pl["pos"], []).append(1.0 - pl["share"])
    need_avg = {cid: {g: sum(v) / len(v) for g, v in d.items() if v} for cid, d in need.items()}

    # متوسط قيمة سوقية لكل نادي: عشان الوجهة تكون في مستوى اللاعب، مش نادي أضعف منه بكتير
    club_mv = {}
    for pl in players:
        club_mv.setdefault(pl["club_id"], []).append(pl["mv"] or 0)
    club_avg = {c: (sum(v) / len(v)) for c, v in club_mv.items() if v}

    for pl in players:
        dests = []
        mine = math.log(max(pl["mv"] or 1, 1))
        for cid, gs in need_avg.items():
            if cid == pl["club_id"]:
                continue
            info = clubs.get(cid) or {}
            if info.get("comp") not in ("GB1", "ES1", "IT1", "L1", "FR1"):
                continue
            gap = gs.get(pl["pos"])
            if gap is None or gap < 0.45:      # مفيش فراغ حقيقي في مركزه
                continue
            avg = club_avg.get(cid)
            if not avg:
                continue
            my_club_avg = club_avg_all.get(pl["club_id"]) or 0
            avg = club_avg_all.get(cid) or avg
            if my_club_avg and avg:
                ratio = avg / my_club_avg
                if ratio < 0.45 or ratio > 2.5:     # نادي أصغر أو أكبر من مستواه بكتير
                    continue
            if abs(math.log(max(avg, 1)) - mine) > 1.05:   # فرق المستوى كبير
                continue
            dests.append((cid, info["name"], info["comp"], gap * (1.0 - abs(math.log(max(avg, 1)) - mine) / 1.4)))
        dests.sort(key=lambda d: -d[3])
        top = dests[:3]
        pl["dest_clubs"] = [{"club": d[1], "club_id": d[0], "league": BIG5[d[2]], "gap": round(d[3], 3)} for d in top]
        players_by_id = None

    # اللاعب اللي مفيش نادي واحد بياخده بنسبة معقولة مبننشرلوش نسبة،
    # لأن البقاء لوحده ١٠٠٪ هي ادعاء مش عندنا دليل عليه.
    no_dest = [pl["name"] for pl in players if not pl["dest_clubs"]]
    players = [pl for pl in players if pl["dest_clubs"]]

    # النسب: البقاء + كل وجهة = ١٠٠ بالظبط (تقريب أكبر باقي)
    for pl in players:
        p = pl["p_leave"]
        weights = [d["gap"] for d in pl["dest_clubs"]] or [1.0]
        tot = sum(weights) or 1.0
        raw = [("stay", 1.0 - p)] + [(d["club"], p * w / tot) for d, w in zip(pl["dest_clubs"], weights)]
        pct = [(k, v * 100.0) for k, v in raw]
        base = [(k, int(math.floor(v))) for k, v in pct]
        rest = 100 - sum(v for _, v in base)
        order = sorted(range(len(pct)), key=lambda i: -(pct[i][1] - base[i][1]))
        out_pct = [list(x) for x in base]
        for i in order[:max(0, rest)]:
            out_pct[i][1] += 1
        pl["pct"] = [{"label": k, "pct": v} for k, v in out_pct]
        pl["stay"] = out_pct[0][1]
        # جملة «ليه» بالكلام من غير أرقام: الأرقام مكانها الخانات، مش جوه جملة
        bits = []
        if pl["share"] < 0.3:
            bits.append("بيبدأ قليل من ماتشات فريقه")
        elif pl["share"] < 0.55:
            bits.append("بيبدأ نص ماتشات فريقه تقريباً")
        else:
            bits.append("من الأساسيين في فريقه")
        # العقد مش بيتكتب في السطر: تاريخ انتهائه من لقطة يوليو ٢٠٢٦ المجمّدة،
        # فأي لاعب جدّد بعدها هيطلع بتصريح غلط. بيفضل في ملف الداتا بتاريخه.
        # الداتا بتقول إن الزحمة في المركز مرتبطة ببقاء أكتر مش برحيل أكتر،
        # فالجملة بتوصف الحالة مش بتدّعي إنها سبب في الرحيل.
        if pl["mates"] >= 3:
            bits.append("وفيه كام لاعب ثابت في مركزه")
        elif pl["mates"] >= 1:
            bits.append("وفيه زميل أو اتنين في مركزه")
        else:
            bits.append("ومفيش حد ثابت في مركزه غيره")
        if pl["age"] and pl["age"] <= 23:
            bits.append("وسنه صغير")
        pl["why"] = "، ".join(bits)

    players.sort(key=lambda p: -p["p_leave"])
    out = {"updated": TODAY.isoformat(), "snapshot": SNAP.isoformat(),
           "as_of": {"club": "our own ingested ESPN lineups, latest appearance per player",
                     "contract": "Transfermarkt players table, frozen early July 2026 (undated field)",
                     "market_value": "Transfermarkt player_valuations, latest dated row per player",
                     "valuations": "Transfermarkt player_valuations, latest 2026-06-12",
                     "transfers_and_games": "Transfermarkt transfers and games, latest 2026-07-06"},
           "skipped_no_destination": no_dest,
           "model": {"version": MODEL_VERSION,
                     "fit": "logistic regression on nine transfer windows 2016/17-2024/25",
                     "features": list(COEF) if FIT else [],
                     "contract_in_score": False,
                     "coefficients_standardized": FIT.get("coefficients_standardized"),
                     "intercept": FIT.get("intercept"),
                     "recalibrated_intercept": FIT.get("recalibrated_intercept"),
                     "means": FIT.get("means"), "scales": FIT.get("scales"),
                     "train_rows": FIT.get("train_rows"), "test_rows": FIT.get("test_rows"),
                     "train_rate": FIT.get("train_rate"), "test_rate": FIT.get("test_rate"),
                     "holdout_window": FIT.get("holdout_window"),
                     "test_auc": FIT.get("test_auc"), "test_brier": FIT.get("test_brier"),
                     "baseline_brier": FIT.get("baseline_brier"),
                     "test_accuracy_at_50": FIT.get("test_accuracy_at_50"),
                     "top_decile_precision": FIT.get("top_decile_precision"),
                     "top_decile_lift": FIT.get("top_decile_lift"),
                     "calibration_test": FIT.get("calibration_test_recalibrated") or FIT.get("calibration_test"),
                     "brier_shipped": FIT.get("test_brier_recalibrated"),
                     "mean_pred_holdout": FIT.get("test_mean_pred_recalibrated")},
           "players": players}
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # لقطة append-only في كل بناء: الأرقام بتتحفظ بتاريخها وبنسخة الموديل
    try:
        import snapshot_transfer
        snapshot_transfer.main()
    except Exception as exc:      # اللقطة مش بتوقف بناء الصفحة
        print("snapshot failed:", exc)
    print("players", len(players))
    top = sorted(players, key=lambda p: -p["p_leave"])[:5]
    for p in top:
        print(" ", p["name"], p["club"], p["pos"], "leave=%.2f" % p["p_leave"], "share=%.2f" % p["share"], "months=", p["months_left"], "dests=", [d["club"] for d in p["dest_clubs"]])


if __name__ == "__main__":
    sys.exit(main())
