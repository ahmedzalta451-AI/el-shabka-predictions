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


AR_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر",
             "نوفمبر", "ديسمبر"]


def ar_when(date, time):
    """2026-12-05 + 20:00 -> السبت 5 ديسمبر الساعة 8:00 مساءً (كنص عربي)"""
    from datetime import date as _d
    out = ""
    try:
        y, m, dd = map(int, date.split("-"))
        out = f"{AR_DAYS[_d(y, m, dd).weekday()]} {dd} {AR_MONTHS[m - 1]}"
    except Exception:  # noqa: BLE001
        out = date or ""
    try:
        hh, mm = map(int, time.split(":"))
        suffix = "صباحًا" if hh < 12 else "مساءً"
        out += f" - {(hh % 12) or 12}:{mm:02d} {suffix}"
    except Exception:  # noqa: BLE001
        pass
    return out


def has_ar(s):
    return any("\u0600" <= c <= "\u06ff" for c in s)


def tfont(d, text, size, maxw):
    """خط الاسم: عربي لو الاسم عربي، وإلا إنجليزي."""
    return fit(d, ar(text) if has_ar(text) else text, "ar" if has_ar(text) else "en", size, maxw)


def center(d, y, text, f, fill, w=1080):
    d.text((w / 2, y), text, font=f, fill=fill, anchor="mm")


def render(home, away, league, date, time, p, fmt="story", conf_line=""):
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
    center(d, y + (122 if story else 94), ar(ar_when(date, time)), font("ar_r", 32 if story else 26), MUTED)

    # الفريقين
    if story:
        y += 110
    y += 215 if story else 160
    big = 84 if story else 62
    home_ar, away_ar = home, away
    for name in (home_ar, away_ar):
        txt = ar(name) if has_ar(name) else name
        center(d, y, txt, tfont(d, name, big, 920), TEXT)
        if name == home_ar:
            center(d, y + (95 if story else 68), "vs", font("en_r", 40 if story else 30), MUTED)
            y += 190 if story else 136
    y += 70 if story else 62

    # الاحتمالات
    pct = [round(v * 100) for v in p]
    pct[pct.index(max(pct))] += 100 - sum(pct)       # مجموعهم 100
    rows = [(home, pct[0], C_HOME), (None, pct[1], C_DRAW), (away, pct[2], C_AWAY)]
    rh = 190 if story else 128
    fs = 40 if story else 30
    for nm, val, col in rows:
        d.rounded_rectangle((70, y, W - 70, y + rh - 24), 28, fill=CARD, outline=LINE, width=2)
        ry = y + (rh - 24) * 0.30
        word = ar("فوز" if nm else "تعادل")
        d.text((W - 70 - 36, ry), word, font=font("ar", fs), fill=TEXT, anchor="rm")
        if nm:
            wx = W - 70 - 36 - d.textlength(word, font=font("ar", fs)) - 14
            d.text((wx, ry), nm, font=fit(d, nm, "en", fs, 420), fill=TEXT, anchor="rm")
        d.text((70 + 36, y + (rh - 24) * 0.30), f"{val}%", font=font("en", 56 if story else 42),
               fill=col, anchor="lm")
        bx0, bx1 = 106, W - 106
        by = y + (rh - 24) * 0.74
        d.rounded_rectangle((bx0, by - 9, bx1, by + 9), 9, fill=(12, 21, 18))
        wfill = max(18, (bx1 - bx0) * val / 100)
        d.rounded_rectangle((bx1 - wfill, by - 9, bx1, by + 9), 9, fill=col)
        y += rh

    if conf_line:
        center(d, y + (22 if story else 20), ar(conf_line), fit(d, ar(conf_line), "ar_r", 30 if story else 24, 940), MUTED)
    foot = ar("احتمالات من موديل إحصائي، مش ضمان") 
    center(d, H - (150 if story else 24), foot, font("ar_r", 30 if story else 24), MUTED)
    if story:
        center(d, H - 90, "el.shabka", font("en", 36), C_HOME)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
