"""تصدير اللقطات: CSV و Excel من مدى تواريخ.

صف واحد لكل لاعب في كل لقطة، أعمدة إنجليزي بأسماء ثابتة، من غير خلايا مدمجة
ومن غير عناوين عربي عشان الملف يفتح في أي أداة من غير مشاكل.
"""
import argparse
import csv
import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP_DIR = os.path.join(ROOT, "data", "snapshots", "transfer")
RECORD = os.path.join(ROOT, "data", "record_transfer.json")

SNAP_COLS = ["snapshot_id", "snapshot_date", "created_at", "model_version",
             "player", "club", "club_id", "league", "position", "sub_position", "age",
             "starts", "team_games", "starts_share", "months_left", "contract_end", "contract_status",
             "teammates_same_position", "market_value_eur",
             "p_leave", "p_stay_pct",
             "dest1_club", "dest1_pct", "dest2_club", "dest2_pct", "dest3_club", "dest3_pct"]
OUT_COLS = ["snapshot_id", "player", "club", "p_stay_pct", "settle_after",
            "settled", "actual_club", "moved", "p_actual_club", "log_loss"]


def load_snapshots(date_from, date_to):
    out = []
    for path in sorted(glob.glob(os.path.join(SNAP_DIR, "*.json"))):
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        day = d.get("snapshot_date") or ""
        if date_from and day < date_from:
            continue
        if date_to and day > date_to:
            continue
        out.append(d)
    return out


def snap_rows(snaps):
    rows = []
    for s in snaps:
        for p in s.get("players", []):
            dests = p.get("destinations") or []
            r = {"snapshot_id": s["snapshot_id"], "snapshot_date": s["snapshot_date"],
                 "created_at": s["created_at"], "model_version": s["model_version"]}
            r.update({k: p.get(k) for k in ("player", "club", "club_id", "league", "position",
                                            "sub_position", "age", "starts", "team_games",
                                            "starts_share", "months_left", "contract_end",
                                            "contract_status",
                                            "teammates_same_position", "market_value_eur",
                                            "p_leave", "p_stay_pct")})
            for i in range(3):
                r["dest%d_club" % (i + 1)] = dests[i]["club"] if i < len(dests) else None
                r["dest%d_pct" % (i + 1)] = dests[i]["pct"] if i < len(dests) else None
            rows.append(r)
    return rows


def outcome_rows():
    if not os.path.exists(RECORD):
        return []
    rec = json.load(open(RECORD, encoding="utf-8"))
    rows = []
    for e in rec.get("entries", []):
        for p in (e.get("claims") or {}).get("players", []):
            rows.append({"snapshot_id": e.get("id"), "player": p.get("player"),
                         "club": p.get("club"), "p_stay_pct": p.get("stay_pct"),
                         "settle_after": e.get("settle_after"),
                         "settled": bool(e.get("settled")),
                         "actual_club": None, "moved": None,
                         "p_actual_club": None, "log_loss": None})
    return rows


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom", default="")
    ap.add_argument("--to", dest="dto", default="")
    ap.add_argument("--out", default=os.path.join(ROOT, "exports"))
    args = ap.parse_args()

    snaps = load_snapshots(args.dfrom, args.dto)
    if not snaps:
        raise SystemExit("مفيش لقطات في المدى ده")
    rows = snap_rows(snaps)
    outs = outcome_rows()

    os.makedirs(args.out, exist_ok=True)
    tag = "%s_%s" % (args.dfrom or "start", args.dto or "now")
    p_snap = os.path.join(args.out, "transfer_snapshots_%s.csv" % tag)
    p_out = os.path.join(args.out, "transfer_outcomes_%s.csv" % tag)
    p_xlsx = os.path.join(args.out, "transfer_%s.xlsx" % tag)
    write_csv(p_snap, SNAP_COLS, rows)
    write_csv(p_out, OUT_COLS, outs)

    import pandas as pd
    with pd.ExcelWriter(p_xlsx, engine="xlsxwriter") as xw:
        pd.DataFrame(rows, columns=SNAP_COLS).to_excel(xw, sheet_name="snapshots", index=False)
        pd.DataFrame(outs, columns=OUT_COLS).to_excel(xw, sheet_name="outcomes", index=False)
        ws = xw.sheets["snapshots"]
        for i, c in enumerate(SNAP_COLS):
            ws.set_column(i, i, max(10, min(28, len(c) + 4)))
        ws.freeze_panes(1, 0)
    print("snapshots", len(snaps), "rows", len(rows), "outcome rows", len(outs))
    print("csv", os.path.relpath(p_snap, ROOT))
    print("xlsx", os.path.relpath(p_xlsx, ROOT))
    print("cols", len(SNAP_COLS), ",".join(SNAP_COLS))


if __name__ == "__main__":
    main()
