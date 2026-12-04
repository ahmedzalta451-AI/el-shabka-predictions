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


def _meetings(n):
    """صيغة العدد مع مرة: 1 مرة واحدة، 2 مرتين، 3-10 مرات، 11+ مرة."""
    if n == 1:
        return "مرة واحدة"
    if n == 2:
        return "مرتين"
    if 3 <= n <= 10:
        return f"{n} مرات"
    return f"{n} مرة"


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
    # 1) الموديل واخد قراره ولا محتار (الفرق بين أول وتاني اختيار)
    s = sorted(p, reverse=True)
    labels = [home, "التعادل", away]
    order = sorted(range(3), key=lambda i: -p[i])
    lead, second = labels[order[0]], labels[order[1]]
    gap = round((s[0] - s[1]) * 100)
    if gap < 10:
        why.append({"warn": True, "text": f"الموديل محتار: {lead} {round(s[0]*100)}% ووراه {second} {round(s[1]*100)}% على بعد {gap} نقاط بس، فالنتيجة ممكن تروح لأي اتجاه"})
    else:
        why.append({"warn": False, "text": f"الموديل مش محتار: {lead} {round(s[0]*100)}% وأقرب واحد وراه {second} {round(s[1]*100)}%"})
    # 2) المسابقة دي الموديل اتدرب عليها ولا لأ
    if competition and trained(competition):
        why.append({"warn": False, "text": f"الموديل بيعرف {competition} كويس لأنه اتدرب على ماتشاته"})
    elif competition:
        why.append({"warn": True, "text": f"{competition} مش من الدوريات اللي الموديل اتدرب عليها، فمش بنقدر نقيس نسبة صح التوقع هنا"})
    # 3) قد إيه الموديل عارف كل فريق، وبياناته حديثة ولا لأ
    h, a = P.resolve(home), P.resolve(away)
    q10 = float(P.state["matches"].quantile(0.1))
    for name, rs in ((home, h), (away, a)):
        if rs is None:
            why.append({"warn": True, "text": f"الموديل ما شافش {name} قبل كده خالص، فالتوقع هنا مبني على معلومات ناقصة"}); continue
        n = int(P.state.loc[rs, "matches"])
        low = n < q10
        if low:
            why.append({"warn": True, "text": f"الموديل شاف {name} في {n} مباراة بس، أقل من أغلب الفرق، فبيعرفه أقل"})
        else:
            why.append({"warn": False, "text": f"الموديل شاف {name} في {n} مباراة، يعني بيعرفه كويس"})
        last = str(P.state.loc[rs, "last_date"])
        f = FORM.get(rs) or []
        if f:
            last = max(last, f[-1]["date"])
        d = _days(last, match_date) if match_date else None
        if d is not None and d >= 0:
            if d == 0:
                why.append({"warn": False, "text": f"آخر ماتش لـ{name} عندنا النهاردة، فالبيانات حديثة جداً"})
            elif d == 1:
                why.append({"warn": False, "text": f"آخر ماتش لـ{name} عندنا إمبارح، فالبيانات حديثة"})
            elif d > 14:
                why.append({"warn": True, "text": f"آخر ماتش لـ{name} عندنا من {d} يوم، فجوة طويلة ممكن تكون الفورمة اتغيرت فيها"})
            else:
                why.append({"warn": False, "text": f"آخر ماتش لـ{name} عندنا من {d} يوم، فالبيانات حديثة"})
    # 4) لقاءات سابقة
    if h and a:
        key = "|".join(sorted([h, a]))
        r = H2H.get(key)
        if r:
            first = key.split("|")[0]
            hw, dr, aw = (r[0], r[1], r[2]) if first == h else (r[2], r[1], r[0])
            parts = []
            if hw:
                parts.append(f"{home} فاز {hw}")
            if dr:
                parts.append(f"تعادل {dr}")
            if aw:
                parts.append(f"{away} فاز {aw}")
            zeros = []
            if not hw:
                zeros.append(f"فوز لـ{home}")
            if not dr:
                zeros.append("تعادل")
            if not aw:
                zeros.append(f"فوز لـ{away}")
            base = f"اتقابلوا {_meetings(r[3])}: " + "، ".join(parts)
            if zeros:
                base += "، ومفيش " + " ولا ".join(zeros)
            pick = labels[order[0]]
            if r[3] >= 3 and dr >= hw and dr >= aw and dr * 5 >= r[3] * 2:
                imp, wr = "، فتاريخياً الماتش ده بيتقفل", True
            elif hw > aw and hw > dr:
                imp, wr = f"، فالتاريخ في صف {home}", pick != home
            elif aw > hw and aw > dr:
                imp, wr = f"، فالتاريخ في صف {away}", pick != away
            else:
                imp, wr = "، فمفيش كفة واضحة من التاريخ", True
            why.append({"warn": wr, "text": base + imp})
        else:
            why.append({"warn": True, "text": "دي أول مرة يتقابلوا في البيانات، فمفيش تاريخ بينهم يرجّح كفة"})
    # كارت الثقة المنخفضة لازم يبقى فيه سبب واضح تحت "اللي بيقلل ثقتنا"
    if out.get("level") == "منخفضة":
        why.append({"warn": True, "text": "التوقعات اللي زي دي بتصح أقل من النص، فخدها بحذر"})
    out["warns"] = sum(1 for w in why if w["warn"])
    return out


def short_line(c):
    """سطر واحد للكارت (من غير رموز خاصة عشان الخط)."""
    if not c or "level" not in c:
        return ""
    if c["level"] == "غير مقاس":
        return "ثقة غير مقاسة - المسابقة دي مش في بيانات الموديل"
    return f"ثقة {c['level']} - التوقعات اللي زي دي بتصح {c['hit']} مرة من كل 100"
