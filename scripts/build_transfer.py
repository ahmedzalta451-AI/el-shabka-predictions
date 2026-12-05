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
        players.append({"name": name, "club": cname, "club_id": cid, "league": BIG5[comp],
                        "league_ar": AR[BIG5[comp]], "pos": g, "sub": sub, "age": round(age, 1) if age else None,
                        "starts": st, "team_games": games, "share": round(share, 3),
                        "contract": ced.date().isoformat() if ced else None,
                        "contract_status": ("unknown_expired" if (ced and ced.date() <= TODAY)
                                            else ("known" if ced else "unknown")),
                        "months_left": round(ml, 1) if ml is not None else None,
                        "mates": mates, "mv": mv, "p_leave": 0.0,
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

    KEYS = ("minutes", "contract", "age", "depth")
    for i, key in enumerate(KEYS):
        vals = [pl["_f"][i] for pl in players]
        m = sum(vals) / len(vals)
        sd = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5 or 1.0
        for pl in players:
            pl.setdefault("_z", [0.0, 0.0, 0.0, 0.0])[i] = (pl["_f"][i] - m) / sd
    for pl in players:
        z = BASE + sum(W[k] * pl["_z"][i] for i, k in enumerate(KEYS)) / SCALE
        pl["p_leave"] = min(0.95, max(0.02, sig(z)))
        pl.pop("_f", None)
        pl.pop("_z", None)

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
        if pl["months_left"] is None:
            bits.append("عقده غير معروف")
        elif pl["months_left"] <= 12:
            bits.append("عقده بيخلص قريب")
        else:
            bits.append("عقده لسه فاضل فيه وقت")
        if pl["mates"] >= 3:
            bits.append("وفيه زحمة في مركزه")
        elif pl["mates"] >= 1:
            bits.append("وفيه زميل أو اتنين في مركزه")
        else:
            bits.append("ومفيش زحمة في مركزه")
        if pl["age"] and pl["age"] <= 23:
            bits.append("وسنه صغير")
        pl["why"] = "، ".join(bits)

    players.sort(key=lambda p: -p["p_leave"])
    out = {"updated": TODAY.isoformat(), "snapshot": SNAP.isoformat(),
           "skipped_no_destination": no_dest,
           "features": ["minutes", "contract", "age", "depth"],
           "weights": W, "players": players}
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
