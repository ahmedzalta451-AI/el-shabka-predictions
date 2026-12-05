"""لقطة يومية من صفحة الانتقالات، append-only.

كل لقطة ملف مستقل باسم وقت إنشائها، فيه كل قيمة دخلت الموديل وكل نسبة خرجت،
بالأرقام الخام. مفيش لقطة بتتكتب فوق لقطة، ولو الموديل اتغير اللقطات القديمة
بتفضل زي ما هي.
"""
import datetime as dt
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "transfer.json")
DIR = os.path.join(ROOT, "data", "snapshots", "transfer")
INDEX = os.path.join(DIR, "index.jsonl")

MODEL_VERSION = "transfer-logit-v1-2026-12-05"


def main():
    src = json.load(open(SRC, encoding="utf-8"))
    now = dt.datetime.now().astimezone()
    sid = now.strftime("%Y-%m-%dT%H%M%S")
    path = os.path.join(DIR, sid + ".json")
    n = 1
    while os.path.exists(path):            # نفس الثانية: مبنكتبش فوق حد
        n += 1
        path = os.path.join(DIR, "%s-%d.json" % (sid, n))

    rows = []
    for p in src.get("players", []):
        dests = [x for x in p.get("pct", []) if x.get("label") != "stay"]
        rows.append({
            "player": p["name"], "club": p["club"], "club_id": p.get("club_id"),
            "league": p.get("league"), "position": p.get("pos"), "sub_position": p.get("sub"),
            "age": p.get("age"),
            "starts": p.get("starts"), "team_games": p.get("team_games"), "starts_share": p.get("share"),
            "months_left": p.get("months_left"), "contract_end": p.get("contract"),
            "contract_status": p.get("contract_status"),
            "teammates_same_position": p.get("mates"), "market_value_eur": p.get("mv"),
            "p_leave": p.get("p_leave"), "p_stay_pct": p.get("stay"),
            "destinations": [{"club": d["label"], "pct": d["pct"]} for d in dests],
            "why_ar": p.get("why"),
        })

    snap = {
        "snapshot_id": sid, "snapshot_date": now.date().isoformat(),
        "created_at": now.isoformat(timespec="seconds"),
        "model_version": MODEL_VERSION,
        "contract_snapshot": src.get("snapshot"),
        "weights": src.get("weights"), "features": src.get("features"),
        "players": rows,
    }
    json.dump(snap, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(INDEX, "a", encoding="utf-8") as f:
        f.write(json.dumps({"snapshot_id": sid, "file": os.path.basename(path),
                            "date": snap["snapshot_date"], "players": len(rows),
                            "model_version": MODEL_VERSION}, ensure_ascii=False) + "\n")
    print("snapshot", sid, "players", len(rows), "->", os.path.relpath(path, ROOT))


if __name__ == "__main__":
    main()
