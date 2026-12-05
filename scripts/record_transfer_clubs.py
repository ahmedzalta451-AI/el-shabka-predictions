"""سطر سجل للنادي الحالي: النادي بقى من تشكيلاتنا (ESPN) مش من لقطة Transfermarkt.

السطر اللي قبله كان بيقول إن لقطة العقود 2025-07-01؛ ده كان غلط: اللقطة نفسها
بتنتهي في يوليو ٢٠٢٦، والتاريخ القديم كان وسم مكتوب في السجل مش تاريخ في الداتا.
"""
import json
import os
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = timezone(timedelta(hours=2))
ENTRY_ID = "transfer|2026-12-05|clubs-1010"
CORRECTS = "transfer|2026-12-05|fit-0922"
SETTLE_NOTE = "بيتسوى بعد ما يقفل ميركاتو صيف ٢٠٢٧ (٢٠٢٧-٠٩-٠٢)"


def main():
    t = json.load(open(os.path.join(ROOT, "data", "transfer.json"), encoding="utf-8"))
    rec_path = os.path.join(ROOT, "data", "record_transfer.json")
    rec = json.load(open(rec_path, encoding="utf-8"))
    if any(e.get("id") == ENTRY_ID for e in rec["entries"]):
        print("already recorded")
        return
    pl = t["players"]
    changed = [p for p in pl if p.get("club_source") == "espn_lineups"]
    first = sorted(changed, key=lambda p: -p["p_leave"])[:12]
    claims = {
        "players": [{"player": p["name"], "club": p["club"], "league": p["league"],
                     "stay_pct": p["stay"],
                     "destinations": [{"club": r["label"], "pct": r["pct"]} for r in p["pct"][1:]],
                     "p_leave": round(p["p_leave"], 4)} for p in pl[:3]],
        "clubs": {
            "changed": len(changed),
            "pool": len(pl),
            "source": "our own ingested ESPN lineups (data/players/season_matches.json), latest appearance",
            "first_page": [{"player": p["name"], "club": p["club"], "as_of": p.get("club_as_of"),
                            "was_tm_club": None} for p in first],
        },
        "snapshot_dates": {"players_table": "frozen, early July 2026",
                           "player_valuations": "latest 2026-06-12",
                           "transfers_and_games": "latest 2026-07-06"},
    }
    now = datetime.now(TZ).replace(microsecond=0)
    rec["entries"].append({
        "id": ENTRY_ID,
        "kind": "transfer",
        "subject": "الانتقالات — النادي بقى من تشكيلات الموسم الحالي",
        "subject_key": "transfer-2026-12-05",
        "publish_date": "2026-12-05",
        "published_at": now.isoformat(),
        "contract_snapshot": "2026-07 (لاعبين وعقود)، 2026-06-12 (قيم سوقية)",
        "claims": claims,
        "settle_rule": rec["entries"][0]["settle_rule"],
        "settle_note": SETTLE_NOTE,
        "settle_after": "2027-09-02",
        "settled": False,
        "corrects": CORRECTS,
    })
    rec["note"] = ("توقعات صفحة الانتقالات: نسبة بقاء كل لاعب ونسبة كل نادي ممكن يروحه. "
                   "النادي الحالي من تشكيلات الموسم اللي بنقراها، والعقد والقيمة من لقطة Transfermarkt "
                   "بتاعة يوليو ٢٠٢٦. التوقع بيتقفل يوم النشر ومبيتعدلش.")
    json.dump(rec, open(rec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("recorded", ENTRY_ID, "changed", len(changed), "entries", len(rec["entries"]))


if __name__ == "__main__":
    main()
