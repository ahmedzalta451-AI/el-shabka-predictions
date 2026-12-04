# -*- coding: utf-8 -*-
"""
confidence.py - مقياس الثقة لكل توقع. كل رقم هنا طالع من بيانات حقيقية:
  - الباقة وحالة الصح التاريخية: من اختبار الموديل نفسه (model/metrics.json -> calibration، 7,840 ماتش)
  - إشارات "ليه؟": من team_state.csv (عدد الماتشات وآخر ماتش)، form.json، h2h.json، والاحتمالات نفسها.
مفيش أي سبب عام (إصابات، طقس...) لأن البيانات مفيهاش حاجة منها.
"""
import json
from datetime import date as _date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# المسابقات اللي موجودة في بيانات التدريب (الدوريات المحلية). دوري الأبطال مش فيها.
# أي مسابقة اسمها فيه الكلمات دي (أبطال أوروبا، كؤوس...) مش في البيانات، فنسب الباقات متقاسة عليها لأ.
NOT_TRAINED_MARKERS = ("أبطال", "الأوروبي", "كأس", "كاس")


def trained(competition):
    return bool(competition) and not any(m in competition for m in NOT_TRAINED_MARKERS)


def _load(path):
    try:
        return json.loads((ROOT / path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _bands():
    m = _load("model/metrics.json") or {}
    out = []
    for b in m.get("calibration", []):
        try:
            lo, hi = b["bin"].replace("%", "").split("-")
            out.append({"lo": float(lo), "hi": float(hi), "bin": b["bin"], "hit": float(b["actual"]),
                        "pred": float(b["predicted"]), "n": int(b["n"])})
        except Exception:  # noqa: BLE001
            continue
    return out


BANDS = _bands()
H2H = (_load("data/h2h.json") or {}).get("pairs", {})
FORM = (_load("data/form.json") or {}).get("teams", {})


def level(hit):
    """الصيغة: نسبة الصح التاريخية للباقة >= 60% عالية، 45-60 متوسطة، أقل من 45 منخفضة."""
    return "عالية" if hit >= 0.60 else ("متوسطة" if hit >= 0.45 else "منخفضة")


def band_for(top_pct):
    for b in BANDS:
        if b["lo"] <= top_pct < b["hi"] or (b is BANDS[-1] and top_pct >= b["lo"]):
            return b
    return None


def _days(frm, to):
    try:
        return (_date.fromisoformat(to) - _date.fromisoformat(frm)).days
    except Exception:  # noqa: BLE001
        return None


def confidence(P, home, away, p, competition="", match_date=""):
    """P = Predictor، p = [H, D, A] كنسب. بيرجع dict فيه الباقة والمستوى وقايمة إشارات."""
    top = max(p) * 100
    b = band_for(top)
    out = {"top": round(top), "why": []}
    if competition and not trained(competition):
        out.update({"level": "غير مقاس", "band": b["bin"] if b else "", "measured": False})
    elif b:
        out.update({"band": b["bin"], "hit": round(b["hit"] * 100), "n": b["n"], "level": level(b["hit"])})
    why = out["why"]
    # 1) الفرق بين أول وتاني احتمال
    s = sorted(p, reverse=True)
    gap = round((s[0] - s[1]) * 100)
    why.append({"warn": gap < 10, "text": f"الفرق بين أعلى احتمال وتاني احتمال {gap} نقطة" + (" (صغير، النتيجة ممكن تروح لأي اتجاه)" if gap < 10 else "")})
    # 2) المسابقة في بيانات التدريب
    if competition and trained(competition):
        why.append({"warn": False, "text": f"{competition} موجود في بيانات تدريب الموديل"})
    elif competition:
        why.append({"warn": True, "text": f"{competition} مش في بيانات التدريب (الموديل اتدرب على الدوريات المحلية بس)، فنسب الصح المقاسة مش بتنطبق عليه"})
    # 3) عدد الماتشات + آخر ماتش لكل فريق
    h, a = P.resolve(home), P.resolve(away)
    q10 = float(P.state["matches"].quantile(0.1))
    for name, rs in ((home, h), (away, a)):
        if rs is None:
            why.append({"warn": True, "text": f"{name}: مفيش بيانات عنه في الموديل"}); continue
        n = int(P.state.loc[rs, "matches"])
        low = n < q10
        why.append({"warn": low, "text": f"{name}: {n} ماتش في بيانات التدريب" + (f" (قليل، أقل من أغلب الفرق)" if low else "")})
        last = str(P.state.loc[rs, "last_date"])
        f = FORM.get(rs) or []
        if f:
            last = max(last, f[-1]["date"])
        d = _days(last, match_date) if match_date else None
        if d is not None and d >= 0:
            why.append({"warn": d > 14, "text": f"{name}: آخر ماتش في بياناتنا من {d} يوم" + (" (فجوة طويلة)" if d > 14 else "")})
    # 4) لقاءات سابقة
    if h and a:
        key = "|".join(sorted([h, a]))
        r = H2H.get(key)
        if r:
            first = key.split("|")[0]
            hw, dr, aw = (r[0], r[1], r[2]) if first == h else (r[2], r[1], r[0])
            why.append({"warn": False, "text": f"اتقابلوا {r[3]} مرة في البيانات: {home} فاز {hw}، تعادل {dr}، {away} فاز {aw}"})
        else:
            why.append({"warn": True, "text": "ما اتقابلوش قبل كده في البيانات (مفيش تاريخ بينهم)"})
    out["warns"] = sum(1 for w in why if w["warn"])
    return out


def short_line(c):
    """سطر واحد للكارت (من غير رموز خاصة عشان الخط)."""
    if not c or "level" not in c:
        return ""
    if c["level"] == "غير مقاس":
        return "ثقة غير مقاسة - المسابقة دي مش في بيانات الموديل"
    return f"ثقة {c['level']} - في الباقة دي التوقع كان صح {c['hit']} مرة من كل 100"
