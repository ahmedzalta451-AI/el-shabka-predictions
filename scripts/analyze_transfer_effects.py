"""تحليلين مطلوبين قبل نشر الموديل:

١) أثر العقد: النافذة الوحيدة اللي فيها العقد متاح هي 2025/26 (لقطة العقود 2025-07-01)،
   فبنقدّر معامل العقد عليها لوحدها مع خطأه المعياري.
٢) إشارة «الزحمة في المركز»: بنضيف قوة النادي كمتغير تحكم ونشوف الإشارة بتفضل سالبة ولا لأ.
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.linear_model import LogisticRegression

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fit_transfer_model import build_panel, features, DB  # noqa: E402

import duckdb  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "data", "transfer_model_effects.json")
COLS = ["minutes_share", "age", "mates", "mv_change_12m", "minutes_trend", "level_vs_club"]


def logit(df, cols, label):
    """لوجستيك بأيدينا: معاملات من sklearn، والأخطاء المعيارية من هسه المصفوفة."""
    X = np.column_stack([np.ones(len(df))] + [df[c].astype(float).values for c in cols])
    y = df["moved"].astype(float).values
    lr = LogisticRegression(fit_intercept=False, max_iter=5000).fit(X, y)
    beta = lr.coef_[0]
    p = 1.0 / (1.0 + np.exp(-(X @ beta)))
    W = p * (1 - p)
    cov = np.linalg.inv(X.T @ (X * W[:, None]))
    se = np.sqrt(np.diag(cov))
    z = beta / se
    pval = 2 * (1 - norm.cdf(np.abs(z)))
    ll1 = float(np.sum(y * np.log(p + 1e-12) + (1 - y) * np.log(1 - p + 1e-12)))
    base = float(y.mean())
    ll0 = float(np.sum(y * np.log(base) + (1 - y) * np.log(1 - base)))
    out = {"label": label, "n": int(len(df)), "moved_rate": round(base, 4),
           "pseudo_r2": round(1 - ll1 / ll0, 4)}
    for i, c in enumerate(cols, start=1):
        out[c] = {"coef": round(float(beta[i]), 4), "se": round(float(se[i]), 4),
                  "z": round(float(z[i]), 2), "p": round(float(pval[i]), 4)}
    return out


def main():
    con = duckdb.connect(DB, read_only=True)
    df = features(build_panel(con))

    # ---- ١) أثر العقد على نافذة 2025 بس
    contracts = con.execute("""
        select player_id, contract_expiration_date from players
        where contract_expiration_date is not null
    """).fetchdf()
    contracts["contract_end"] = pd.to_datetime(contracts["contract_expiration_date"])
    w25 = df[df["window"] == 2025].merge(contracts[["player_id", "contract_end"]],
                                         on="player_id", how="left")
    cutoff = pd.Timestamp("2025-06-30")
    w25["contract_months"] = ((w25["contract_end"] - cutoff).dt.days / 30.44)
    w25.loc[w25["contract_months"] <= 0, "contract_months"] = np.nan
    has = w25[w25["contract_months"].notna()].copy()
    print("2025 window rows", len(w25), "with contract", len(has),
          "moved rate", round(float(has["moved"].mean()), 3))
    res = {"window": 2025, "rows_with_contract": int(len(has)),
           "share_of_window": round(len(has) / max(1, len(w25)), 3)}
    res["without_contract"] = logit(has, COLS, "no contract term")
    res["with_contract"] = logit(has, COLS + ["contract_months"], "with contract months")
    c = res["with_contract"]["contract_months"]
    res["contract_verdict"] = ("significant" if c["p"] < 0.05 else "not distinguishable from zero")

    # ---- ٢) الزحمة مقابل قوة النادي
    df["club_strength"] = np.log(df["avg_mv"].clip(lower=1))
    pooled = df.dropna(subset=COLS + ["club_strength"])
    res["mates_only"] = logit(pooled, COLS, "mates without club strength")
    res["mates_controlled"] = logit(pooled, COLS + ["club_strength"], "mates with club strength")

    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: (v if not isinstance(v, dict) else {kk: v[kk] for kk in v if kk in ("n", "mates", "club_strength", "contract_months", "pseudo_r2")}) for k, v in res.items()}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
