#!/usr/bin/env python3
"""سجل علني لكل حاجة الموقع بيتوقعها غير الماتشات (الماتشات في data/record.json).

القواعد اللي السجل مبني عليها:
- ملف منفصل لكل نوع: record_projection.json / record_scorers.json / record_awards.json.
- append-only: التوقع بيتكتب مرة، ومبيتعدلش بعد كده ولا بيتمسح.
- مفتاح التكرار: kind + subject_key + publish_date. نفس المفتاح مرتين = مفيش كتابة.
- الحسم بيتكتب مرة واحدة مع الدليل. أي محاولة حسم تانية بتترفض.
- التصحيح = إدخال جديد فيه corrects بيشاور على القديم، والقديم بيفضل زي ما هو.

الاستخدام:
  python scripts/record_ledger.py publish-projection [--date YYYY-MM-DD] [--force]
  python scripts/record_ledger.py settle --kind projection --id ID --result-file f.json
  python scripts/record_ledger.py status
"""
import json, os, sys, argparse
from datetime import datetime, date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

FILES = {
    "projection": "record_projection.json",
    "scorers": "record_scorers.json",
    "awards": "record_awards.json",
}

NOTES = {
    "projection": "إسقاط الترتيب النهائي للدوريات الخمسة الكبرى، مرة كل شهر لكل دوري. التوقع بيتقفل يوم النشر ومبيتعدلش.",
    "scorers": "أي توقع بننشره عن ترتيب الهدافين. جدول هدافي البريميرليج المعروض على صفحة اللاعبين مش توقع، ده جدول حقيقي من ويكيبيديا، فمش بيتسجل هنا.",
    "awards": "معادلة الكرة الذهبية: الأوزان المجمّدة اللي بنحسب بيها، ونتيجتها على كل جايزة جاية.",
}

SETTLE_RULES = {
    "projection": "بنقارن الإسقاط بالترتيب النهائي الفعلي بعد آخر جولة: الفريق اللي طلع الأول عندنا، وترتيب البطل في إسقاطنا، ومتوسط فرق الترتيب لكل الفرق.",
    "scorers": "بنقارن ترتيبنا النهائي بجدول الهدافين الرسمي في آخر الموسم.",
    "awards": "بنحسب ترتيب الموسم بأوزان المعادلة المجمّدة، ونقارن أول اسم عندنا بالفايز اللي اتعلن.",
}


def _path(kind):
    return os.path.join(DATA, FILES[kind])


def load(kind):
    p = _path(kind)
    if not os.path.exists(p):
        return {"kind": kind, "schema": 1, "note": NOTES[kind], "entries": []}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(kind, obj):
    obj["updated"] = date.today().isoformat()
    tmp = _path(kind) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path(kind))


def key_of(kind, subject_key, publish_date):
    return "%s|%s|%s" % (kind, subject_key, publish_date)


def find(ledger, kind, subject_key, publish_date):
    k = key_of(kind, subject_key, publish_date)
    for e in ledger["entries"]:
        if e["id"] == k:
            return e
    return None


def publish(kind, subject, subject_key, publish_date, claims, settle_rule, settle_note,
            evidence, corrects=None):
    """بيضيف إدخال جديد. لو المفتاح موجود بيرجع الإدخال القديم من غير كتابة."""
    ledger = load(kind)
    old = find(ledger, kind, subject_key, publish_date)
    if old:
        return old, False
    entry = {
        "id": key_of(kind, subject_key, publish_date),
        "kind": kind,
        "subject": subject,
        "subject_key": subject_key,
        "publish_date": publish_date,
        "published_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "claims": claims,
        "settle_rule": settle_rule,
        "settle_note": settle_note,
        "status": "pending",
        "result": None,
        "settled_at": None,
        "evidence": evidence,
        "corrects": corrects,
    }
    ledger["entries"].append(entry)
    save(kind, ledger)
    return entry, True


def settle(kind, entry_id, result, evidence):
    """بيكتب النتيجة مرة واحدة. لو الإدخال متحسم قبل كده بيرفض."""
    ledger = load(kind)
    for e in ledger["entries"]:
        if e["id"] != entry_id:
            continue
        if e["result"] is not None:
            raise SystemExit("already settled: %s" % entry_id)
        e["result"] = result
        e["status"] = "settled"
        e["settled_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        e["settle_evidence"] = evidence
        save(kind, ledger)
        return e
    raise SystemExit("no such entry: %s" % entry_id)


# ------------------------------------------------------------------ projection
LEAGUES = ["E0", "SP1", "I1", "D1", "F1"]


def publish_projection(publish_date=None, force=False):
    sim = json.load(open(os.path.join(DATA, "simulation.json"), encoding="utf-8"))
    season = str(sim.get("season") or "")
    out = []
    for lg in sim.get("leagues", []):
        if lg.get("code") not in LEAGUES:
            continue
        teams = sorted(lg.get("teams", []), key=lambda t: (t.get("exp_rank") if t.get("exp_rank") is not None else 99))
        if not teams:
            continue
        d = publish_date or date.today().isoformat()
        ledger = load("projection")
        skey = "%s-%s" % (lg["code"], season)
        if not force:
            same_month = [e for e in ledger["entries"]
                          if e["subject_key"] == skey and e["publish_date"][:7] == d[:7]]
            if same_month:
                out.append((skey, "skipped: already published this month"))
                continue
        leader = teams[0]
        n_rel = lg.get("relegation_spots", 0) or 0
        rel = [t["team"] for t in sorted(teams, key=lambda t: t.get("exp_pts", 0))[:n_rel]] if n_rel else []
        claims = {
            "leader": {"team": leader["team"], "exp_pts": round(leader.get("exp_pts", 0), 1),
                       "title_pct": round(leader.get("title", 0), 1)},
            "order": [{"team": t["team"], "exp_rank": t.get("exp_rank"), "exp_pts": t.get("exp_pts")}
                      for t in teams],
            "relegation_pick": rel,
            "points_now": {t["team"]: t.get("pts") for t in teams},
        }
        ev = {
            "source": "data/simulation.json",
            "generated": sim.get("generated"),
            "sims": sim.get("sims"),
            "results_through": lg.get("results_through"),
            "remaining_matches": lg.get("remaining_matches"),
        }
        entry, wrote = publish(
            "projection",
            subject="%s %s" % (lg.get("name", lg["code"]), season),
            subject_key=skey,
            publish_date=d,
            claims=claims,
            settle_rule=SETTLE_RULES["projection"],
            settle_note="بعد آخر جولة في الموسم",
            evidence=ev,
        )
        out.append((skey, "written" if wrote else "skipped: key exists"))
    return out


def status():
    rows = []
    for kind in FILES:
        led = load(kind)
        pend = [e for e in led["entries"] if e["status"] == "pending"]
        sett = [e for e in led["entries"] if e["status"] == "settled"]
        rows.append((kind, len(led["entries"]), len(pend), len(sett)))
    return rows


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("publish-projection")
    p1.add_argument("--date")
    p1.add_argument("--force", action="store_true")
    p2 = sub.add_parser("settle")
    p2.add_argument("--kind", required=True, choices=list(FILES))
    p2.add_argument("--id", required=True)
    p2.add_argument("--result-file", required=True)
    sub.add_parser("status")
    a = ap.parse_args()
    if a.cmd == "publish-projection":
        for skey, msg in publish_projection(a.date, a.force):
            print(skey, msg)
    elif a.cmd == "settle":
        result = json.load(open(a.result_file, encoding="utf-8"))
        ev = result.pop("evidence", None)
        e = settle(a.kind, a.id, result, ev)
        print("settled", e["id"])
    else:
        for r in status():
            print("%-11s total=%-4d pending=%-4d settled=%d" % r)


if __name__ == "__main__":
    main()
