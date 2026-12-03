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
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from predictor import Predictor  # noqa: E402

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


@app.get("/")
def index():
    return FileResponse(ROOT / "api" / "static" / "index.html")
