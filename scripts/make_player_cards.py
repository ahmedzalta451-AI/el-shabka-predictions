#!/usr/bin/env python3
"""make_player_cards.py — كارت مشاركة لكل لاعب (1080x1350) من أرقامنا.

مفيش صور لاعبين: أرقام وخط ولون بس. الكارت بيتولّد من data/players/cards.json،
فكارت أي لاعب بيكلّف صفر.
"""
import json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import card as C  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

W, H = 1080, 1350
OUT = ROOT / "data" / "players" / "cards"
ACCENT = C.C_HOME


def render(p):
    img = Image.new("RGB", (W, H), C.BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 8], fill=ACCENT)
    d.text((W / 2, 96), C.ar("الشبكة"), font=C.font("ar", 46), fill=ACCENT, anchor="mm")
    season = "%s/%s" % (p["season"], str(int(p["season"]) + 1)[2:])
    d.text((W / 2, 158), season, font=C.font("en", 30), fill=C.MUTED, anchor="mm")
    d.line([(90, 208), (W - 90, 208)], fill=C.LINE, width=2)

    ar_name = (p.get("name_ar") or "").strip()
    y = 330
    if ar_name:
        f = C.fit(d, C.ar(ar_name), "ar", 116, W - 170)
        d.text((W / 2, y), C.ar(ar_name), font=f, fill=C.TEXT, anchor="mm")
        y += 118
    d.text((W / 2, y), p["name"], font=C.fit(d, p["name"], "en", 50, W - 220), fill=C.MUTED, anchor="mm")
    y += 92
    d.text((W / 2, y), p["club"], font=C.fit(d, p["club"], "en", 38, W - 240), fill=C.MUTED, anchor="mm")

    stats = [("أهداف", p["goals"]), ("صناعة", p["assists"]), ("دقايق", p["mins"])]
    top, boxh, gap = 665, 210, 26
    bw = (W - 180 - 2 * gap) / 3
    for i, (label, val) in enumerate(stats):
        x0 = 90 + i * (bw + gap)
        d.rounded_rectangle([x0, top, x0 + bw, top + boxh], radius=26, fill=C.CARD, outline=C.LINE, width=2)
        d.text((x0 + bw / 2, top + 58), C.ar(label), font=C.font("ar", 40), fill=C.MUTED, anchor="mm")
        d.text((x0 + bw / 2, top + 145), str(val), font=C.font("en", 76), fill=C.TEXT, anchor="mm")

    d.rounded_rectangle([90, 940, W - 90, 1112], radius=26, fill=C.CARD, outline=ACCENT, width=3)
    d.text((W - 130, 1026), C.ar("تقييم الشبكة"), font=C.font("ar", 44), fill=C.MUTED, anchor="rm")
    d.text((150, 1026), "%.1f" % p["rating"], font=C.font("en", 92), fill=ACCENT, anchor="lm")

    d.text((W / 2, 1205), C.ar("التقييم على الأهداف والصناعة والدقايق بس"), font=C.font("ar_r", 28), fill=C.MUTED, anchor="mm")
    d.text((W / 2, 1255), "Data: Transfermarkt  ·  el-shabka-predictions-api.vercel.app",
           font=C.font("en_r", 24), fill=(93, 114, 105), anchor="mm")
    return img


def main():
    src = json.load(open(ROOT / "data" / "players" / "cards.json", encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in src["rows"]:
        if not p.get("name_ar"):
            continue
        render(p).save(OUT / ("%s.png" % p["pid"]), optimize=True)
        n += 1
    print("cards:", n, "->", OUT)


if __name__ == "__main__":
    main()
