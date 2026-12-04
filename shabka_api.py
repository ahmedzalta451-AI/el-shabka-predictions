# -*- coding: utf-8 -*-
"""
api/main.py — الـ API بتاع توقعات الشبكة (FastAPI)
==================================================
ده السيرفر اللي بيخلي الموديل متاح لأي حد على النت:

  GET  /                 → صفحة الموقع (HTML)
  GET  /api/health       → حالة الموديل
  GET  /api/teams        → كل الفرق المتاحة
  POST /api/predict      → {"home": "...", "away": "..."} → احتمالات فوز/تعادل/خسارة

شغّل محليا:  uvicorn shabka_api:app --reload
افتح:        http://127.0.0.1:8000
"""

import json
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from predictor import Predictor  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

app = FastAPI(title="EL SHABKA Predictions API", version="1.0",
              description="احتمالات فوز/تعادل/خسارة لأي ماتش بين فريقين")

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

P = Predictor()          # بنحمّل الموديل مرة واحدة عند تشغيل السيرفر


class Match(BaseModel):
    home: str
    away: str


@app.get("/api/health")
def health():
    return {"status": "ok", "trained_until": P.trained_until,
            "n_matches": P.n_matches, "teams": len(P.state)}


@app.get("/api/teams")
def teams():
    return [{"team": t, "league": l} for t, l in zip(P.state.index, P.state["league"])]


@app.post("/api/predict")
def predict(m: Match):
    r = P.predict(m.home, m.away)
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error", "فريق غير معروف"))
    return r


def _json_file(name: str):
    path = ROOT / "data" / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="مفيش بيانات")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")),
                        headers={"Cache-Control": "public, max-age=600"})


@app.get("/api/form")
def form():
    """آخر 5 نتائج حقيقية لكل فريق."""
    return _json_file("form.json")


@app.get("/api/xg")
def xg():
    """ماتشات حديثة: الـ xG المتوقع vs الأهداف الفعلية."""
    return _json_file("xg_cards.json")


@app.get("/api/record")
def record():
    """سجل التوقعات العلني."""
    return _json_file("record.json")


COMP_ORDER = {"دوري أبطال أوروبا": 0, "الدوري الإنجليزي": 1, "الدوري الإسباني": 2}


def _cairo_today():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Africa/Cairo")).date()
    except Exception:  # noqa: BLE001
        return (datetime.now(timezone.utc) + timedelta(hours=2)).date()


def _entries():
    return json.loads((ROOT / "data" / "record.json").read_text(encoding="utf-8"))["entries"]


@app.get("/api/today")
def today(date: str = ""):
    """ماتشات اليوم (بتوقيت القاهرة) مرتبة: الأبطال، بعدين الإنجليزي، بعدين الإسباني، وكل واحد بالوقت.
    لو مفيش ماتشات في اليوم ده بيرجع أقرب يوم فيه ماتشات (fallback=true)."""
    ents = _entries()
    asked = date or _cairo_today().isoformat()
    days = sorted({e["date"] for e in ents})
    day, fallback = asked, False
    if day not in days:
        later = [d for d in days if d >= asked]
        if not later:
            return {"date": asked, "asked": asked, "fallback": False, "matches": [],
                    "prev": days[-1] if days else None, "next": None}
        day, fallback = later[0], True
    ms = [e for e in ents if e["date"] == day]
    ms.sort(key=lambda e: (COMP_ORDER.get(e["competition"], 9), e["time"], e["home"]))
    out = [{"date": e["date"], "time": e["time"], "competition": e["competition"],
            "home": e["home"], "away": e["away"], "p": e["p"], "pick": e.get("pick"),
            "result": e.get("result")} for e in ms]
    i = days.index(day)
    return {"date": day, "asked": asked, "fallback": fallback, "matches": out,
            "prev": days[i - 1] if i > 0 else None, "next": days[i + 1] if i + 1 < len(days) else None}


@app.get("/api/card")
def card_image(home: str, away: str, date: str = "", format: str = "story", download: int = 0):
    """كارت مشاركة PNG: format=story (1080x1920) أو square (1080x1080)."""
    import card
    if format not in ("story", "square"):
        raise HTTPException(status_code=400, detail="format لازم story أو square")
    cands = [e for e in _entries() if e["home"] == home and e["away"] == away]
    if date:
        cands = [e for e in cands if e["date"] == date]
    else:
        cands = [e for e in cands if e["date"] >= _cairo_today().isoformat()] or cands
    cands.sort(key=lambda e: e["date"])
    if cands:
        e = cands[0]
        p, league, d, t, h, a = e["p"], e["competition"], e["date"], e["time"], e["home"], e["away"]
    else:
        r = P.predict(home, away)
        if not r.get("ok"):
            raise HTTPException(status_code=404, detail=r.get("error", "فريق غير معروف"))
        pr = r["probabilities"]
        p, league, d, t, h, a = [pr["home_win"], pr["draw"], pr["away_win"]], r["league"], date, "", r["home"], r["away"]
    png = card.render(h, a, league, d, t, p, format)
    headers = {"Cache-Control": "public, max-age=600"}
    if download:
        headers["Content-Disposition"] = "attachment; filename=" + f"el-shabka-{h}-vs-{a}-{format}.png".replace(" ", "_").replace("'", "")
    return Response(png, media_type="image/png", headers=headers)


@app.get("/")
def index():
    return FileResponse(ROOT / "api" / "static" / "today.html")


@app.get("/today")
def today_page():
    return FileResponse(ROOT / "api" / "static" / "today.html")


@app.get("/record")
def record_page():
    return FileResponse(ROOT / "api" / "static" / "record.html")


@app.get("/simulation")
def simulation_page():
    return FileResponse(ROOT / "api" / "static" / "simulation.html")


@app.get("/api/simulation")
def simulation():
    """محاكاة باقي الموسم (data/simulation.json بيتبني بـ scripts/build_simulation.py)."""
    return _json_file("simulation.json")


@app.get("/shell.js")
def shell_js():
    return FileResponse(ROOT / "api" / "static" / "shell.js", media_type="application/javascript",
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/predict")
def predict_page():
    return FileResponse(ROOT / "api" / "static" / "index.html")
