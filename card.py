# -*- coding: utf-8 -*-
"""card.py - بيرسم كارت المشاركة (PNG) لأي ماتش: ستوري 1080x1920 أو مربع 1080x1080."""
import io
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parent / "assets" / "fonts"
BG, CARD, LINE = (10, 15, 13), (18, 26, 23), (34, 50, 44)
TEXT, MUTED = (233, 242, 238), (143, 168, 160)
C_HOME, C_DRAW, C_AWAY = (37, 211, 102), (245, 179, 1), (59, 157, 255)
_cache = {}


def font(kind, size):
    key = (kind, size)
    if key not in _cache:
        name = {"ar": "NotoSansArabic-Bold.ttf", "ar_r": "NotoSansArabic-Regular.ttf",
                "en": "NotoSans-Bold.ttf", "en_r": "NotoSans-Regular.ttf"}[kind]
        _cache[key] = ImageFont.truetype(str(FONTS / name), size, layout_engine=ImageFont.Layout.BASIC)
    return _cache[key]


def ar(s):
    return get_display(arabic_reshaper.reshape(s))


def fit(d, text, kind, size, maxw):
    while size > 20 and d.textlength(text, font=font(kind, size)) > maxw:
        size -= 2
    return font(kind, size)


def center(d, y, text, f, fill, w=1080):
    d.text((w / 2, y), text, font=f, fill=fill, anchor="mm")


def render(home, away, league, date, time, p, fmt="story"):
    """p = [home, draw, away] كنسب 0..1"""
    W = 1080
    H = 1920 if fmt == "story" else 1080
    story = fmt == "story"
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # توهج أخضر خفيف فوق
    glow = Image.new("RGB", (W, H), BG)
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-200, -500, W + 200, 500), fill=(18, 50, 39))
    from PIL import ImageFilter
    img = Image.blend(img, glow.filter(ImageFilter.GaussianBlur(140)), 0.9)
    d = ImageDraw.Draw(img)

    top = 150 if story else 80
    center(d, top, ar("الشبكة"), font("ar", 110 if story else 80), C_HOME)
    center(d, top + (95 if story else 70), "EL SHABKA", font("en", 34 if story else 28), MUTED)

    y = top + (240 if story else 170)
    center(d, y, ar("توقعات الماتش"), font("ar", 44 if story else 36), TEXT)
    center(d, y + (66 if story else 52), ar(league), font("ar_r", 36 if story else 28), MUTED)
    when = date + ((" - " + time) if time else "")
    center(d, y + (122 if story else 94), when, font("en_r", 32 if story else 26), MUTED)

    # الفريقين
    if story:
        y += 110
    y += 215 if story else 160
    big = 84 if story else 62
    for name in (home, away):
        center(d, y, name, fit(d, name, "en", big, 920), TEXT)
        if name == home:
            center(d, y + (95 if story else 68), "vs", font("en_r", 40 if story else 30), MUTED)
            y += 190 if story else 136
    y += 70 if story else 62

    # الاحتمالات
    pct = [round(v * 100) for v in p]
    pct[pct.index(max(pct))] += 100 - sum(pct)       # مجموعهم 100
    rows = [(home + " " + ar("فوز"), pct[0], C_HOME), (ar("تعادل"), pct[1], C_DRAW),
            (away + " " + ar("فوز"), pct[2], C_AWAY)]
    # الاسم لازم يبان بعربي صح: نرسم "فوز" + الاسم منفصلين
    labels = [(home, "فوز", C_HOME), (None, "تعادل", C_DRAW), (away, "فوز", C_AWAY)]
    rh = 190 if story else 128
    for (lab, val, col), (nm, word, _) in zip(rows, labels):
        d.rounded_rectangle((70, y, W - 70, y + rh - 24), 28, fill=CARD, outline=LINE, width=2)
        d.text((W - 70 - 36, y + (rh - 24) * 0.30), ar(word), font=font("ar", 40 if story else 30),
               fill=TEXT, anchor="rm")
        if nm:
            f = fit(d, nm, "en", 40 if story else 30, 420)
            d.text((W - 70 - 36 - d.textlength(ar(word), font=font("ar", 40 if story else 30)) - 14,
                    y + (rh - 24) * 0.30), nm, font=f, fill=TEXT, anchor="rm")
        d.text((70 + 36, y + (rh - 24) * 0.30), f"{val}%", font=font("en", 56 if story else 42),
               fill=col, anchor="lm")
        bx0, bx1 = 106, W - 106
        by = y + (rh - 24) * 0.74
        d.rounded_rectangle((bx0, by - 9, bx1, by + 9), 9, fill=(12, 21, 18))
        wfill = max(18, (bx1 - bx0) * val / 100)
        d.rounded_rectangle((bx1 - wfill, by - 9, bx1, by + 9), 9, fill=col)
        y += rh

    foot = ar("احتمالات من موديل إحصائي، مش ضمان") 
    center(d, H - (150 if story else 62), foot, font("ar_r", 30 if story else 24), MUTED)
    if story:
        center(d, H - 90, "el.shabka", font("en", 36), C_HOME)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
