"""يسجل توقعات صفحة الانتقالات في السجل، مرة واحدة لكل يوم نشر.

كل لاعب منشور بياخد سطر بقاعدة تسوية وتاريخ. السطور القديمة مبتتلمسش أبداً:
لو اليوم ده متسجل قبل كده، السكربت بيقول كده ويخرج من غير ما يكتب حاجة.
"""
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "transfer.json")
OUT = os.path.join(ROOT, "data", "record_transfer.json")

SETTLE_DATE = "2027-09-02"          # أول يوم بعد ما ميركاتو صيف ٢٠٢٧ يقفل
SETTLE_RULE = (
    "بيتسوى بعد ما يقفل ميركاتو صيف ٢٠٢٧ (٢٠٢٧-٠٩-٠٢). بناخد النادي اللي اللاعب "
    "انتقل ليه فعلاً من Transfermarkt، أو بقاءه لو مازال في نفس النادي. بنحسب مجموع "
    "مربعات الخطأ على الخانات اللي نشرناها (البقاء + كل نادي مسمّى). لو انتقل لنادي "
    "مش من اللي سميناهم، كل الخانات بتتحسب غلط والنادي ده مبيتحسبش في أي خانة. "
    "السطر بيتكتب مرة واحدة ومبيتعدلش."
)


def main(corrects=None):
    src = json.load(open(SRC, encoding="utf-8"))
    today = src.get("updated") or dt.date.today().isoformat()
    entry_id = "transfer|%s" % today
    if corrects:
        entry_id = "%s|corr-%s" % (entry_id, dt.datetime.now().strftime("%H%M%S"))

    rec = {"kind": "transfer", "schema": 1,
           "note": "توقعات صفحة الانتقالات: نسبة بقاء كل لاعب ونسبة كل نادي ممكن يروحه، "
                   "الحساب من دقايقه وسنه وعدد اللاعبين الثابتين في مركزه، والعقد بيتعرض كسياق. التوقع بيتقفل يوم النشر ومبيتعدلش.",
           "entries": []}
    if os.path.exists(OUT):
        rec = json.load(open(OUT, encoding="utf-8"))

    if any(e.get("id") == entry_id for e in rec.get("entries", [])):
        print("already recorded:", entry_id)
        return

    picks = []
    for p in src.get("players", []):
        dests = [{"club": x["label"], "pct": x["pct"]} for x in p["pct"] if x["label"] != "stay"]
        picks.append({"player": p["name"], "club": p["club"], "league": p["league"],
                      "pos": p["pos"], "age": p["age"],
                      "stay_pct": p["stay"], "destinations": dests,
                      "inputs": {"starts": p["starts"], "team_games": p["team_games"],
                                 "share": p["share"], "months_left": p["months_left"],
                                 "mates": p["mates"], "contract": p["contract"]}})

    rec.setdefault("entries", []).append({
        "id": entry_id, "kind": "transfer",
        "subject": "الانتقالات — %d لاعب" % len(picks),
        "subject_key": "transfer-%s" % today,
        "publish_date": today,
        "published_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "contract_snapshot": src.get("snapshot"),
        "claims": {"players": picks},
        "settle_rule": SETTLE_RULE,
        "settle_note": "بيتسوى بعد ما يقفل ميركاتو صيف ٢٠٢٧ (٢٠٢٧-٠٩-٠٢)",
        "settle_after": SETTLE_DATE,
        "settled": False,
    })
    if corrects:
        rec["entries"][-1]["corrects"] = corrects
        rec["entries"][-1]["subject"] = "الانتقالات — %d لاعب (تصحيح)" % len(picks)
    json.dump(rec, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("recorded", entry_id, "players", len(picks))


if __name__ == "__main__":
    import sys
    corr = None
    if "--corrects" in sys.argv:
        corr = sys.argv[sys.argv.index("--corrects") + 1]
    main(corr)
