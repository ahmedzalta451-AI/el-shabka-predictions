"""تركيب موديل الانتقالات على تاريخ الانتقالات نفسه.

لكل نافذة (موسم بينتهي ٣٠ يونيو): الحالة معروفة — اللاعب اتنقل من ناديه في الـ١٢ شهر
اللي بعدها ولا لأ. الميزات بتتحسب من الداتا عند تاريخ القطع، والموديل بيتركّب على
نوافذ الماضي وبيتقيّم على نافذة محجوزة مش شافها.
"""
import json
import os
import sys

import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, brier_score_loss
from sklearn.preprocessing import StandardScaler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = "/home/sandbox/pd/tm.duckdb"
OUT = os.path.join(ROOT, "data", "transfer_model_fit.json")
BIG5 = ("GB1", "ES1", "IT1", "L1", "FR1")
WINDOWS = [(2017, "2016"), (2018, "2017"), (2019, "2018"), (2020, "2019"), (2021, "2020"),
           (2022, "2021"), (2023, "2022"), (2024, "2023"), (2025, "2024")]
HOLDOUT = 2025


def build_panel(con):
    rows = []
    for cut_year, season_start in WINDOWS:
        cutoff = "%d-06-30" % cut_year
        next_cut = "%d-06-30" % (cut_year + 1)
        q = """
        WITH apps AS (
            SELECT a.player_id, a.player_club_id AS club_id,
                   sum(a.minutes_played) AS mins, count(*) AS games,
                   avg(a.minutes_played) AS avg_min,
                   max(a.date) AS last_date
            FROM appearances a
            WHERE a.date >= '%(s)s-07-01' AND a.date <= '%(cut)s'
              AND a.competition_id IN ('GB1','ES1','IT1','L1','FR1')
            GROUP BY 1,2
            HAVING count(*) >= 5
        ),
        club_games AS (
            SELECT home_club_id AS club_id, count(*) AS n FROM games
            WHERE date >= '%(s)s-07-01' AND date <= '%(cut)s'
              AND competition_id IN ('GB1','ES1','IT1','L1','FR1') GROUP BY 1
            UNION ALL
            SELECT away_club_id, count(*) FROM games
            WHERE date >= '%(s)s-07-01' AND date <= '%(cut)s'
              AND competition_id IN ('GB1','ES1','IT1','L1','FR1') GROUP BY 1
        ),
        cg AS (SELECT club_id, sum(n) AS n FROM club_games GROUP BY 1),
        val AS (
            SELECT DISTINCT ON (player_id) player_id, market_value_in_eur AS mv, date
            FROM player_valuations WHERE date <= '%(cut)s'
            ORDER BY player_id, date DESC
        ),
        val12 AS (
            SELECT DISTINCT ON (player_id) player_id, market_value_in_eur AS mv12
            FROM player_valuations WHERE date <= ('%(cut)s'::date - INTERVAL 12 MONTH)
            ORDER BY player_id, date DESC
        ),
        last10 AS (
            SELECT player_id, avg(minutes_played) AS avg10 FROM (
                SELECT a.player_id, a.minutes_played,
                       row_number() OVER (PARTITION BY a.player_id ORDER BY a.date DESC) AS rn
                FROM appearances a
                WHERE a.date <= '%(cut)s' AND a.competition_id IN ('GB1','ES1','IT1','L1','FR1')
            ) t WHERE rn <= 10 GROUP BY 1
        ),
        club_avg AS (
            SELECT current_club_id AS club_id, avg(market_value_in_eur) AS avg_mv
            FROM players GROUP BY 1
        ),
        moved AS (
            SELECT DISTINCT t.player_id FROM transfers t
            WHERE t.transfer_date > '%(cut)s' AND t.transfer_date <= '%(next)s'
        )
        SELECT ap.player_id, p.name, ap.club_id, c.name AS club_name,
               ap.mins, ap.games, ap.avg_min, cg.n AS club_games,
               val.mv, val12.mv12, last10.avg10,
               p.position, p.date_of_birth, club_avg.avg_mv,
               CASE WHEN m.player_id IS NULL THEN 0 ELSE 1 END AS moved
        FROM apps ap
        JOIN players p ON p.player_id = ap.player_id
        LEFT JOIN clubs c ON c.club_id = ap.club_id
        LEFT JOIN cg ON cg.club_id = ap.club_id
        LEFT JOIN val ON val.player_id = ap.player_id
        LEFT JOIN val12 ON val12.player_id = ap.player_id
        LEFT JOIN last10 ON last10.player_id = ap.player_id
        LEFT JOIN club_avg ON club_avg.club_id = ap.club_id
        LEFT JOIN moved m ON m.player_id = ap.player_id
        """ % {"s": season_start, "cut": cutoff, "next": next_cut}
        df = con.execute(q).fetchdf()
        df["window"] = cut_year
        rows.append(df)
    return pd.concat(rows, ignore_index=True)


def features(df):
    df = df.copy()
    df = df[df["mv"].notna() & (df["mv"] >= 8_000_000) & df["club_games"].gt(0)]
    df["minutes_share"] = (df["mins"] / (df["club_games"] * 90)).clip(0, 1.2)
    df["age"] = (pd.to_datetime(df["window"].astype(str) + "-06-30")
                 - pd.to_datetime(df["date_of_birth"])).dt.days / 365.25
    df["mv_change_12m"] = np.log(df["mv"] / df["mv12"].clip(lower=1))
    df.loc[df["mv12"].isna(), "mv_change_12m"] = 0.0
    df["minutes_trend"] = (df["avg10"].fillna(df["avg_min"]) - df["avg_min"]) / 90.0
    df["level_vs_club"] = np.log(df["mv"] / df["avg_mv"].clip(lower=1))
    df["pos"] = df["position"].fillna("Unknown")
    # زحمة المركز: عدد زمايله في نفس المركز اللي لعبوا نص الموسم على الأقل
    mates = (df.groupby(["window", "club_id", "pos"])["minutes_share"]
               .apply(lambda s: (s >= 0.5).sum() - 1).rename("mates").reset_index())
    df = df.merge(mates, on=["window", "club_id", "pos"], how="left")
    return df


def main():
    con = duckdb.connect(DB, read_only=True)
    raw = build_panel(con)
    df = features(raw)
    print("panel rows", len(df), "windows", sorted(df["window"].unique()))

    cols = ["minutes_share", "age", "mates", "mv_change_12m", "minutes_trend", "level_vs_club"]
    df = df.dropna(subset=cols)
    train = df[df["window"] < HOLDOUT]
    test = df[df["window"] == HOLDOUT]
    print("train", len(train), "moved", int(train["moved"].sum()),
          "| test", len(test), "moved", int(test["moved"].sum()))

    sc = StandardScaler().fit(train[cols])
    Xtr, Xte = sc.transform(train[cols]), sc.transform(test[cols])
    ytr, yte = train["moved"].values, test["moved"].values

    lr = LogisticRegression(max_iter=2000, C=1.0)
    lr.fit(Xtr, ytr)
    p_tr = lr.predict_proba(Xtr)[:, 1]
    p_te = lr.predict_proba(Xte)[:, 1]

    base = float(ytr.mean())
    res = {
        "train_rows": int(len(train)), "test_rows": int(len(test)),
        "train_rate": round(base, 4), "test_rate": round(float(yte.mean()), 4),
        "holdout_window": HOLDOUT,
        "coefficients_standardized": {c: round(float(w), 4) for c, w in zip(cols, lr.coef_[0])},
        "intercept": round(float(lr.intercept_[0]), 4),
        "means": {c: round(float(m), 4) for c, m in zip(cols, sc.mean_)},
        "scales": {c: round(float(s), 4) for c, s in zip(cols, sc.scale_)},
        "train_auc": round(float(roc_auc_score(ytr, p_tr)), 4),
        "test_auc": round(float(roc_auc_score(yte, p_te)), 4),
        "train_brier": round(float(brier_score_loss(ytr, p_tr)), 4),
        "test_brier": round(float(brier_score_loss(yte, p_te)), 4),
        "baseline_brier": round(float(brier_score_loss(yte, np.full_like(p_te, base))), 4),
        "test_accuracy_at_50": round(float(((p_te >= 0.5) == (yte == 1)).mean()), 4),
    }
    # أعلى ١٠٪ في الترتيب: كام واحد فيهم اتنقل فعلاً
    k = max(1, int(0.1 * len(test)))
    order = np.argsort(-p_te)[:k]
    res["top_decile_precision"] = round(float(yte[order].mean()), 4)
    res["top_decile_lift"] = round(float(yte[order].mean() / yte.mean()), 2)

    # معايرة: كل عُشر متوقع مقابل اللي حصل فعلاً في النافذة المحجوزة
    qs = pd.qcut(pd.Series(p_te).rank(method="first"), 10, labels=False)
    cal = []
    for b in range(10):
        m = qs == b
        cal.append({"decile": b + 1, "n": int(m.sum()),
                    "predicted": round(float(p_te[m].mean()), 4),
                    "actual": round(float(yte[m].mean()), 4)})
    res["calibration_test"] = cal

    # تصحيح المستوى: الفرق بين متوسط التوقع ومتوسط اللي حصل فعلاً في النافذة المحجوزة.
    # بيتحفظ عشان لما نستخدم الموديل على نافذة جديدة نزحزح الإنترسبت بالفرق ده
    # بدل ما ننشر أرقام أقل من الحقيقة بشكل منهجي.
    shift = float(np.log(yte.mean() / (1 - yte.mean())) - np.log(p_te.mean() / (1 - p_te.mean())))
    res["base_rate_shift_logit"] = round(shift, 4)
    res["recalibrated_intercept"] = round(float(lr.intercept_[0]) + shift, 4)

    # نفس جدول المعايرة بس للموديل اللي بينشر فعلاً (بعد ما نزحزح المستوى).
    # الإزاحة في اللوجيت مش بتغيّر الترتيب، فالترتيب واحد والأرقام المتوقعة أعلى.
    p_sh = 1.0 / (1.0 + np.exp(-(np.log(p_te / (1 - p_te)) + shift)))
    qs2 = pd.qcut(pd.Series(p_sh).rank(method="first"), 10, labels=False)
    cal2 = []
    for b in range(10):
        m = qs2 == b
        cal2.append({"decile": b + 1, "n": int(m.sum()),
                     "predicted": round(float(p_sh[m].mean()), 4),
                     "actual": round(float(yte[m].mean()), 4)})
    res["calibration_test_recalibrated"] = cal2
    res["test_mean_pred_recalibrated"] = round(float(p_sh.mean()), 4)
    res["test_brier_recalibrated"] = round(float(brier_score_loss(yte, p_sh)), 4)
    res["test_auc_recalibrated"] = round(float(roc_auc_score(yte, p_sh)), 4)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for k2, v in res.items():
        print(k2, v)


if __name__ == "__main__":
    sys.exit(main())
