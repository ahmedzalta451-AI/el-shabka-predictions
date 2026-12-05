#!/usr/bin/env python3
"""fetch_arabic_names.py — أسماء اللاعبين بالعربي من Wikidata (CC0).

بياخد data/players/cards.json ويحطّ name_ar لكل لاعب عنده لابل عربي على Wikidata،
وبيسجّل الـQID عشان الاسم يبقى متتبّع. طلب واحد كل شوية، ومفيش أي استخراج تاني من المصدر.
"""
import json, os, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARDS = os.path.join(ROOT, "data", "players", "cards.json")
API = "https://www.wikidata.org/w/api.php"
UA = "ElShabka/1.0 (contact: site owner; player name labels)"
BATCH = 40


def q(titles):
    params = {"action": "wbgetentities", "sites": "enwiki", "titles": "|".join(titles),
              "props": "labels", "languages": "ar|en", "format": "json", "redirects": "yes"}
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def main():
    d = json.load(open(CARDS, encoding="utf-8"))
    rows = d["rows"]
    names = [r["name"] for r in rows if not r.get("name_ar")]
    found = 0
    for i in range(0, len(names), BATCH):
        chunk = names[i:i + BATCH]
        try:
            res = q(chunk)
        except Exception as exc:  # noqa: BLE001
            print("batch failed:", exc, file=sys.stderr)
            time.sleep(3)
            continue
        norm = {n["from"]: n["to"] for n in (res.get("normalized") or [])}
        for ent in (res.get("entities") or {}).values():
            if ent.get("missing") is not None:
                continue
            lab = (ent.get("labels") or {}).get("ar", {}).get("value")
            en = (ent.get("labels") or {}).get("en", {}).get("value")
            if not lab or not en:
                continue
            for r in rows:
                if not r.get("name_ar") and (r["name"] == en or norm.get(r["name"]) == en):
                    r["name_ar"] = lab
                    r["qid"] = ent["id"]
                    found += 1
        time.sleep(2)
    json.dump(d, open(CARDS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    miss = [r["name"] for r in rows if not r.get("name_ar")]
    print("arabic names:", found, "of", len(rows))
    print("missing:", miss)


if __name__ == "__main__":
    main()
