"""بيسجّل سطر جديد في سجل الانتقالات يوثّق الموديل المتدرّب.

السطر القديم مبيتعدلش: كل سطر جديد بيشاور على اللي قبله، والسجل بيحفظ
الأرقام اللي الصفحة نشرتها وقت النشر + جدول المعايرة (المتوقع مقابل اللي حصل)
+ تقدير أثر العقد بغموضه + فحص إشارة الزحمة بعد ضبط قوة النادي.
"""
import json
import os
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = timezone(timedelta(hours=2))
ENTRY_ID = "transfer|2026-12-05|fit-0922"
CORRECTS = "transfer|2026-12-05|fit-0921"

SUBJECT = "الانتقالات — 323 لاعب (موديل متدرّب)"
SETTLE_RULE = (
    "بيتسوى بعد ما يقفل ميركاتو صيف ٢٠٢٧ (٢٠٢٧-٠٩-٠٢). بناخد النادي اللي اللاعب انتقل ليه "
    "فعلاً من Transfermarkt، أو بقاءه لو مازال في نفس النادي. بنحسب مجموع مربعات الخطأ على "
    "الخانات اللي نشرناها (البقاء + كل نادي مسمّى). لو انتقل لنادي مش من اللي سميناهم، كل "
    "الخانات بتتحسب غلط والنادي ده مبيتحسبش في أي خانة. السطر بيتكتب مرة واحدة ومبيتعدلش."
)


def main():
    t = json.load(open(os.path.join(ROOT, "data", "transfer.json"), encoding="utf-8"))
    fit = json.load(open(os.path.join(ROOT, "data", "transfer_model_fit.json"), encoding="utf-8"))
    eff = json.load(open(os.path.join(ROOT, "data", "transfer_model_effects.json"), encoding="utf-8"))
    rec_path = os.path.join(ROOT, "data", "record_transfer.json")
    rec = json.load(open(rec_path, encoding="utf-8"))

    if any(e.get("id") == ENTRY_ID for e in rec["entries"]):
        print("already recorded:", ENTRY_ID)
        return

    players = t["players"]
    sample = [
        {
            "player": p["name"],
            "club": p["club"],
            "league": p["league"],
            "pos": p["pos"],
            "age": round(p["age"], 1) if p.get("age") else None,
            "stay_pct": p["stay"],
            "destinations": [{"club": r["label"], "pct": r["pct"]}
                             for r in p["pct"][1:]],
            "p_leave": round(p["p_leave"], 4),
            "model_features": p.get("model_features"),
        }
        for p in players[:3]
    ]

    wc = eff["with_contract"]
    cm = wc["contract_months"]
    mc = eff["mates_controlled"]

    claims = {
        "players": sample,
        "model": {
            "version": t["model"]["version"],
            "features": t["model"]["features"],
            "train_rows": fit["train_rows"],
            "test_rows": fit["test_rows"],
            "train_rate": fit["train_rate"],
            "test_rate": fit["test_rate"],
            "holdout_window": fit["holdout_window"],
            "auc": fit["test_auc"],
            "brier": fit.get("test_brier_recalibrated") or fit["test_brier"],
            "baseline_brier": fit["baseline_brier"],
            "accuracy_at_50": fit["test_accuracy_at_50"],
            "top_decile_precision": fit["top_decile_precision"],
            "top_decile_lift": fit["top_decile_lift"],
            "base_rate_shift_logit": fit["base_rate_shift_logit"],
            "intercept": fit["intercept"],
            "recalibrated_intercept": fit["recalibrated_intercept"],
        },
        "calibration": fit.get("calibration_test_recalibrated") or fit["calibration_test"],
        "calibration_basis": "shipped model (intercept shifted by the holdout base-rate difference)",
        "contract": {
            "in_score": False,
            "window": eff["window"],
            "n": wc["n"],
            "moved_rate": wc["moved_rate"],
            "coef_per_month": cm["coef"],
            "se": cm["se"],
            "z": cm["z"],
            "p": cm["p"],
            "pseudo_r2_without": eff["without_contract"]["pseudo_r2"],
            "pseudo_r2_with": wc["pseudo_r2"],
        },
        "mates": {
            "coef": mc["mates"]["coef"],
            "se": mc["mates"]["se"],
            "z": mc["mates"]["z"],
            "club_strength_coef": mc["club_strength"]["coef"],
            "n": mc["n"],
        },
    }

    now = datetime.now(TZ).replace(microsecond=0)
    rec["entries"].append({
        "id": ENTRY_ID,
        "kind": "transfer",
        "subject": SUBJECT,
        "subject_key": "transfer-2026-12-05",
        "publish_date": "2026-12-05",
        "published_at": now.isoformat(),
        "contract_snapshot": "2025-07-01",
        "claims": claims,
        "settle_rule": SETTLE_RULE,
        "settle_note": "بيتسوى بعد ما يقفل ميركاتو صيف ٢٠٢٧ (٢٠٢٧-٠٩-٠٢)",
        "settle_after": "2027-09-02",
        "settled": False,
        "corrects": CORRECTS,
    })
    json.dump(rec, open(rec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("recorded", ENTRY_ID, "entries", len(rec["entries"]))


if __name__ == "__main__":
    main()
