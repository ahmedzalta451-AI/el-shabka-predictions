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

import base64
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from predictor import Predictor  # noqa: E402
from common import LEAGUE_NAMES  # noqa: E402
import confidence as CONF  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

# بنقفل صفحات التوثيق التلقائية (/docs, /openapi.json) عشان مفيش داعي تتعرض للعامة
app = FastAPI(title="EL SHABKA Predictions API", version="1.0",
              docs_url=None, redoc_url=None, openapi_url=None)

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def security_headers(request, call_next):
    try:
        resp = await call_next(request)
    except Exception:  # noqa: BLE001  رسالة عامة بدون أي تفاصيل داخلية
        resp = JSONResponse({"detail": "حصلت مشكلة عندنا، جرّب بعد شوية."}, status_code=500)
    h = resp.headers
    h["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "strict-origin-when-cross-origin"
    h["Content-Security-Policy"] = CSP
    h["X-Frame-Options"] = "DENY"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return resp

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Content-Type"])

P = Predictor()          # بنحمّل الموديل مرة واحدة عند تشغيل السيرفر


class Match(BaseModel):
    home: str
    away: str


RAW_BASE = "https://raw.githubusercontent.com/ahmedzalta451-AI/el-shabka-predictions/main/data/"
FACES_RAW = ("https://raw.githubusercontent.com/ahmedzalta451-AI/el-shabka-predictions/"
             "main/api/static/faces/")
RAW_TTL = 90            # ثواني بين كل فحص للنسخة الحية على جيتهاب
_RAW_CACHE = {}         # name -> {"ts", "etag", "data"}


def _read_json(name: str):
    """بيقرا ملف بيانات للقراءة بس. الأول أحدث نسخة من جيتهاب (الكرون بيكتب هناك على طول،
    من غير ما نستنى إعادة نشر)، وبعدين أي نسخة متخزنة، وفي الآخر النسخة المبندلة مع البيلد.
    أي فشل في جيتهاب ما يوقعش الصفحة أبد: بنرجع للنسخة الأقدم."""
    now = time.time()
    ent = _RAW_CACHE.get(name)
    if ent and now - ent["ts"] < RAW_TTL:
        return ent["data"]
    try:
        req = urllib.request.Request(RAW_BASE + name, headers={"User-Agent": "el-shabka-raw"})
        if ent and ent.get("etag"):
            req.add_header("If-None-Match", ent["etag"])
        with urllib.request.urlopen(req, timeout=4) as r:
            data = json.loads(r.read().decode("utf-8"))
            etag = r.headers.get("ETag")
        if data:  # من cacheاش حمولة فاضية
            _RAW_CACHE[name] = {"ts": now, "etag": etag, "data": data}
            return data
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and ent:
            ent["ts"] = now
            return ent["data"]
    except Exception:  # noqa: BLE001 - جيتهاب بطيء/مش متاح: مكملين بالنسخة الاحتياطية
        pass
    if ent:
        return ent["data"]
    try:
        return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _maybe_reload_elo():
    """لو التقييم العالمي أو حالة الفرق المحلية اتجددوا على جيتهاب (الكرون/الرتريين)، حمّلهم في الموديل الحي.
    كده التوقعات على الموقع بتتبع آخر نتايج من غير إعادة نشر. أي فشل: نفضل على الموجود."""
    try:
        ge = _read_json("global_elo.json")
        if ge and (ge.get("as_of") != P.gelo_as_of or ge.get("n_matches") != P.gelo_meta.get("n_matches")):
            P.refresh_global_elo(ge)
    except Exception:  # noqa: BLE001
        pass
    try:
        meta = _read_json("team_state_meta.json")
        marker = (meta or {}).get("base"), (meta or {}).get("through")
        if meta and marker != getattr(P, "state_marker", None):
            raw = _read_raw("team_state.csv")
            if raw:
                P.refresh_state(raw, marker)
    except Exception:  # noqa: BLE001
        pass


def _read_raw(name: str):
    """نص خام من جيتهاب (للـ CSV)، بنفس منطق _read_json."""
    now = time.time()
    key = "raw:" + name
    ent = _RAW_CACHE.get(key)
    if ent and now - ent["ts"] < RAW_TTL:
        return ent["data"]
    try:
        req = urllib.request.Request(RAW_BASE + name, headers={"User-Agent": "el-shabka-raw"})
        if ent and ent.get("etag"):
            req.add_header("If-None-Match", ent["etag"])
        with urllib.request.urlopen(req, timeout=4) as r:
            text = r.read().decode("utf-8")
            etag = r.headers.get("ETag")
        if text.strip():
            _RAW_CACHE[key] = {"ts": now, "etag": etag, "data": text}
            return text
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and ent:
            ent["ts"] = now
            return ent["data"]
    except Exception:  # noqa: BLE001
        pass
    if ent:
        return ent["data"]
    try:
        return (ROOT / "data" / name).read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return None


@app.get("/api/calibration")
def calibration():
    """جدول المعايرة: نسبة صحة أعلى توقع في كل باقة (من اختبار الموديل على 7,840 ماتش)."""
    return {"bands": [{"band": b["bin"], "predicted": b["pred"], "hit_rate": b["hit"], "n": b["n"],
                       "level": CONF.level(b["hit"])} for b in CONF.BANDS],
            "rule": "عالية لو نسبة الصح >= 60%، متوسطة 45-60%، منخفضة أقل من 45%",
            "scope": "الباقات اتقاست على الدوريات المحلية بس. مفيش قياس لدوري الأبطال، فالمستوى هناك 'غير مقاس'.",
            "source": "model/metrics.json (اختبار الموديل)"}


@app.get("/api/health")
def health():
    """السيرفر شغال + البيانات متحدثة لحد إمتى."""
    rec, form, xg, sim = (_read_json(n) for n in ("record.json", "form.json", "xg_cards.json", "simulation.json"))
    fresh = {
        "record": rec.get("updated") if isinstance(rec, dict) else None,
        "form": form.get("updated") if isinstance(form, dict) else None,
        "xg": xg.get("updated") if isinstance(xg, dict) else None,
        "simulation": sim.get("generated") if isinstance(sim, dict) else None,
    }
    ok = all(v for v in fresh.values())
    g = P.gelo_meta
    v2 = bool(P.cross) and bool(g.get("as_of"))
    return {"status": "ok" if ok else "degraded", "model": "v2-global" if v2 else "v1",
            "trained_until": g["as_of"] if v2 else P.trained_until,
            "n_matches": g["n_matches"] if v2 else P.n_matches,
            "n_cross_matches": g.get("n_cross", 0) if v2 else 0,
            "domestic_trained_until": P.trained_until, "domestic_n_matches": P.n_matches,
            "teams": len(P.state), "data_updated": fresh,
            "today": _cairo_today().isoformat()}


@app.get("/api/teams")
def teams():
    return [{"team": t, "league": l} for t, l in zip(P.state.index, P.state["league"])]


@app.post("/api/predict")
def predict(m: Match):
    _maybe_reload_elo()
    r = P.predict(m.home, m.away)
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error", "فريق غير معروف"))
    return r


def _json_file(name: str, empty=None):
    """بيرجع الملف، ولو مش موجود/بايظ بيرجع `empty` (أو 404 لو مفيش) بدل 500."""
    data = _read_json(name)
    if data is None:
        if empty is not None:
            return JSONResponse(empty, headers={"Cache-Control": "no-store"})
        raise HTTPException(status_code=404, detail="مفيش بيانات")
    return JSONResponse(data, headers={"Cache-Control": "public, max-age=600"})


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
    data = _read_json("record.json")
    if data is None:
        return JSONResponse({"entries": [], "started": "", "error": "data_unavailable"}, headers={"Cache-Control": "no-store"})
    for e in data.get("entries", []):
        e["home_slug"], e["away_slug"] = _team_slug(e["home"]), _team_slug(e["away"])
    return JSONResponse(data, headers={"Cache-Control": "public, max-age=600"})


_LEDGER_FILES = {"projection": "record_projection.json",
                 "transfer": "record_transfer.json",
                 "scorers": "record_scorers.json",
                 "awards": "record_awards.json"}


@app.get("/api/ledger")
def ledger():
    """السجل الطويل: إسقاط الترتيب ومعادلة الكرة الذهبية. بيتسجل قبل الحسم ومبيتعدلش بعده."""
    kinds, notes = {}, {}
    for kind, fn in _LEDGER_FILES.items():
        d = _read_json(fn) or {"entries": []}
        notes[kind] = d.get("note", "")
        slim = []
        for e in d.get("entries", []):
            c = dict(e.get("claims") or {})
            if kind == "transfer":
                ps = c.get("players") or []
                c = {"players": len(ps), "sample": ps[:3],
                     "model": c.get("model"), "calibration": c.get("calibration"),
                     "contract": c.get("contract"), "mates": c.get("mates")}
            if "order" in c:
                c["order_size"] = len(c.pop("order"))
            row = {k: e.get(k) for k in ("id", "subject", "publish_date", "settle_rule",
                                         "settle_note", "settle_after", "status", "result",
                                         "settled_at", "corrects")}
            row["claims"] = c
            slim.append(row)
        kinds[kind] = slim
    return JSONResponse({"kinds": kinds, "notes": notes}, headers={"Cache-Control": "public, max-age=600"})


# ---------------------------------------------------------------- auto-recorded results
# تشغيل تلقائي: Vercel بينادي الراوت ده كل ١٥ دقيقة، بيسجّل نتيجة أي ماتش خلص،
# وبعدين بيعمل كوميت لملف data/record.json على جيتهاب (التوكن في GH_COMMIT_TOKEN).
CRON_REPO = "ahmedzalta451-AI/el-shabka-predictions"
CRON_PATH = "data/record.json"
CRON_BRANCH = "main"


def _gh_headers(token):
    return {"Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "User-Agent": "el-shabka-auto-results"}


def _gh_get_file(token, path=CRON_PATH):
    url = "https://api.github.com/repos/%s/contents/%s?ref=%s" % (CRON_REPO, path, CRON_BRANCH)
    req = urllib.request.Request(url, headers=_gh_headers(token))
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    return base64.b64decode(data["content"]).decode("utf-8"), data["sha"]


def _gh_put_file(token, text, sha, message, path=CRON_PATH):
    url = "https://api.github.com/repos/%s/contents/%s" % (CRON_REPO, path)
    body = json.dumps({"message": message, "branch": CRON_BRANCH, "sha": sha,
                       "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="PUT",
                                 headers=dict(_gh_headers(token), **{"Content-Type": "application/json"}))
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))["commit"]["sha"]


def _load_script(name):
    import importlib.util
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.rsplit(".", 1)[0], str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _auto_results_module():
    return _load_script("auto_results.py")


def _gh_commit_files(token, files, message):
    """كوميت واحد بكل الملفات المتغيرة (Git data API) عشان منعملش كوميت لكل ملف."""
    h = dict(_gh_headers(token), **{"Content-Type": "application/json"})
    base = "https://api.github.com/repos/%s/git" % CRON_REPO

    def call(url, data=None, method=None):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        req = urllib.request.Request(url, data=body, method=method or ("POST" if data is not None else "GET"), headers=h)
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))

    ref = call(base + "/refs/heads/" + CRON_BRANCH)
    head_sha = ref["object"]["sha"]
    head = call(base + "/commits/" + head_sha)
    entries = [{"path": p, "mode": "100644", "type": "blob", "content": t} for p, t in files.items()]
    tree = call(base + "/trees", {"base_tree": head["tree"]["sha"], "tree": entries})
    commit = call(base + "/commits", {"message": message[:120], "tree": tree["sha"], "parents": [head_sha]})
    call(base + "/refs/heads/" + CRON_BRANCH, {"sha": commit["sha"]}, method="PATCH")
    return commit["sha"]


class _GHLineupStore:
    """Store لملفات التشكيلات على جيتهاب: قراءة فردية، وكتابة متجمعة في كوميت واحد في آخر المرور."""
    def __init__(self, token):
        self.token = token
        self.staged = {}

    def get(self, path):
        try:
            text, _sha = _gh_get_file(self.token, path)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None, None
            raise
        return json.loads(text), None

    def put(self, path, obj, token, message):
        self.staged[path] = json.dumps(obj, ensure_ascii=False, indent=1)

    def flush(self, message):
        if not self.staged:
            return None
        return _gh_commit_files(self.token, self.staged, message)


def _collect_lineups(token, record):
    """بيلتقط تشكيلات الماتشات (بيانات تدريب مستقبلية فقط، مش مدخل للموديل). أي فشل: منسجبش اللي اتخزن قبله ونحاول المرة الجاية."""
    try:
        L = _load_script("lineups.py")
        store = _GHLineupStore(token)
        log = L.collect(record.get("entries", []), P.resolve, store, budget_s=25)
        out = {"log": log, "commit": None}
        if store.staged:
            out["commit"] = store.flush("Lineups: %d capture(s), %d file(s)" % (len(log["captured"]), len(store.staged)))
        return out
    except Exception as exc:  # noqa: BLE001
        return {"commit": None, "error": str(exc)[:200]}


@app.get("/api/cron/results")
def cron_results(request: Request):
    """بيسجّل نتايج الماتشات اللي خلصت. بيتنادى من Vercel schedule بسر في الهيدر."""
    secret = os.environ.get("CRON_SECRET", "")
    if not secret or request.headers.get("authorization") != "Bearer " + secret:
        raise HTTPException(status_code=401, detail="unauthorized")
    token = os.environ.get("GH_COMMIT_TOKEN", "")
    if not token:
        return JSONResponse({"ok": False, "error": "no commit token configured"}, status_code=500)
    try:
        text, sha = _gh_get_file(token)
        record = json.loads(text)
        mod = _auto_results_module()
        changed, log, meta = mod.compute(record)
    except Exception as exc:  # noqa: BLE001 - أي فشل: مفيش كتابة، ونحاول تاني المرة الجاية
        return JSONResponse({"ok": False, "changed": False, "error": str(exc)[:300]}, status_code=502)
    commit = None
    if changed:
        try:
            new_text = json.dumps(record, ensure_ascii=False, indent=1)
            done = ", ".join("%s %s" % (r["fixture"].split(" ", 1)[-1], r["score"]) for r in meta["recorded"])
            commit = _gh_put_file(token, new_text, sha, ("Auto-record results: " + done)[:120])
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "changed": True, "commit": None,
                                 "error": str(exc)[:300], "log": log}, status_code=502)
    return {"ok": True, "changed": changed, "commit": commit, "log": log, "meta": meta,
            "global_elo": _refresh_global_elo(token), "tables": _refresh_tables(token),
            "lineups": _collect_lineups(token, record)}


def _refresh_global_elo(token):
    """بيحدّث مقياس التقييم العالمي من نتايج الدوريات والأبطال/اليوروبا. أي فشل: مفيش كتابة وبنحاول بعد 15 دقيقة."""
    try:
        import global_elo
        text, sha = _gh_get_file(token, "data/global_elo.json")
        new, glog = global_elo.refresh(json.loads(text), P.resolve, lambda t: P.state.loc[t, "league"])
        if new is None:
            return {"changed": False, "log": glog[-5:]}
        c = _gh_put_file(token, json.dumps(new, ensure_ascii=False), sha,
                         "Global Elo: %d new match(es), as of %s" % (len([l for l in glog if l.startswith("applied")]), new["as_of"]),
                         "data/global_elo.json")
        return {"changed": True, "commit": c, "log": glog[-8:]}
    except Exception as exc:  # noqa: BLE001
        return {"changed": False, "error": str(exc)[:200]}


def _refresh_tables(token):
    """بيحدّث لقطة جداول الترتيب (data/tables.json) لما الأرقام تتغير. أي جدول مرفوض بنسيبه زي ما هو."""
    try:
        S = _standings_module()
        got, errs = S.fetch_all()
        text, sha = _gh_get_file(token, "data/tables.json")
        cur = json.loads(text)
        comps = dict(cur.get("competitions") or {})
        changed = []
        for slug, t in got.items():
            if not S.same_rows(comps.get(slug), t):
                comps[slug] = t
                changed.append(slug)
        if not changed:
            return {"changed": False, "rejected": errs}
        c = _gh_put_file(token, json.dumps({"competitions": comps}, ensure_ascii=False, indent=1), sha,
                         "Standings: " + ", ".join(changed), "data/tables.json")
        return {"changed": True, "commit": c, "slugs": changed, "rejected": errs}
    except Exception as exc:  # noqa: BLE001
        return {"changed": False, "error": str(exc)[:200]}


# ترتيب ثابت للمسابقات في عرض اليوم: الأهم الأول، مش ترتيب الفيد.
# 0 الأبطال/اليوروبا، 1-5 الدوريات الخمسة الكبرى، 6 بقية الدوريات الأوروبية الأولى، 9 التشامبيونشيب.
COMP_ORDER = {
    "دوري أبطال أوروبا": 0, "الدوري الأوروبي": 0,
    "الدوري الإنجليزي": 1, "الدوري الإنجليزي الممتاز": 1,
    "الدوري الإسباني": 2, "الدوري الإسباني (لا ليغا)": 2,
    "الدوري الإيطالي (سيري آ)": 3,
    "الدوري الألماني (بوندسليغا)": 4,
    "الدوري الفرنسي (ليغ 1)": 5,
    "الدوري الهولندي": 6, "الدوري البرتغالي": 6, "الدوري التركي": 6, "الدوري اليوناني": 6,
    "دوري البطولة الإنجليزي (تشامبيونشيب)": 9,
}
COMP_REST = 7


def _comp_rank(name):
    return COMP_ORDER.get(name, COMP_REST)


def _cairo_today():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Africa/Cairo")).date()
    except Exception:  # noqa: BLE001
        return (datetime.now(timezone.utc) + timedelta(hours=2)).date()


def _entries():
    data = _read_json("record.json")
    raw = data.get("entries") if isinstance(data, dict) else None
    need = ("date", "time", "competition", "home", "away", "p")
    out = []
    for e in raw if isinstance(raw, list) else []:
        if isinstance(e, dict) and all(k in e for k in need) and isinstance(e["p"], list) and len(e["p"]) == 3:
            out.append(e)
    return out


@app.get("/api/today")
def today(date: str = ""):
    """ماتشات اليوم (بتوقيت القاهرة) مرتبة: الأبطال، بعدين الإنجليزي، بعدين الإسباني، وكل واحد بالوقت.
    لو مفيش ماتشات في اليوم ده بيرجع أقرب يوم فيه ماتشات (fallback=true)."""
    ents = _entries()
    if not ents:
        return {"date": date or _cairo_today().isoformat(), "asked": date, "fallback": False, "matches": [],
                "prev": None, "next": None, "error": "data_unavailable"}
    asked = date or _cairo_today().isoformat()
    rows = [(lambda p: (p[0], p[1], e))(_cairo_parts(e)) for e in ents]
    days = sorted({r[0] for r in rows})
    day, fallback = asked, False
    if day not in days:
        later = [d for d in days if d >= asked]
        if not later:
            return {"date": asked, "asked": asked, "fallback": False, "matches": [],
                    "prev": days[-1] if days else None, "next": None}
        day, fallback = later[0], True
    ms = [r for r in rows if r[0] == day]
    ms.sort(key=lambda r: (_comp_rank(r[2]["competition"]), r[2]["competition"], r[1], r[2]["home"]))
    out = [_match(r[2], r[0], r[1]) for r in ms]
    i = days.index(day)
    return {"date": day, "asked": asked, "fallback": fallback, "matches": out,
            "prev": days[i - 1] if i > 0 else None, "next": days[i + 1] if i + 1 < len(days) else None}


def _conf(home, away, p, competition="", date=""):
    """مقياس الثقة؛ لو حصل أي خطأ بيرجع None والصفحة تكمل عادي."""
    try:
        return CONF.confidence(P, home, away, p, competition, date)
    except Exception:  # noqa: BLE001
        return None


def _cairo_zone():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Africa/Cairo")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=2))


def _kickoff_utc(e):
    """موعد انطلاق الماتش كـ UTC. المصدر الموثّق هو kickoff_utc؛ لو مش موجود بناخد التاريخ والوقت المخزنين كـ UTC."""
    k = e.get("kickoff_utc")
    if isinstance(k, str) and k:
        try:
            return datetime.fromisoformat(k.replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:  # noqa: BLE001
            pass
    try:
        return datetime.fromisoformat(e["date"] + "T" + e["time"]).replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _cairo_parts(e):
    """(تاريخ القاهرة، الساعة في القاهرة HH:MM) — التاريخ بيتقلب لوحده للماتشات اللي بعد نص الليل."""
    k = _kickoff_utc(e)
    if k is None:
        return e.get("date", ""), e.get("time", "")
    loc = k.astimezone(_cairo_zone())
    return loc.date().isoformat(), loc.strftime("%H:%M")


# ---------------------------------------------------------------- صفحات الفرق + ترتيب الأسبوع
def _slugify(name):
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "team"


_TEAM_SLUG, _SLUG_TEAM = {}, {}


def _teams_index():
    """لينكات الفرق: بس الفرق اللي ليها ماتشات في البيانات، ومفيش صفحة لغيره."""
    global _TEAM_SLUG, _SLUG_TEAM
    if not _TEAM_SLUG:
        names = sorted({e["home"] for e in _entries()} | {e["away"] for e in _entries()})
        slug_map, used = {}, {}
        for n in names:
            sl = _slugify(n)
            if sl in used:
                sl = "%s-%d" % (sl, len(used))
            used[sl] = n
            slug_map[n] = sl
        _TEAM_SLUG, _SLUG_TEAM = slug_map, {v: k for k, v in slug_map.items()}
    return _TEAM_SLUG


def _team_slug(name):
    return _teams_index().get(name)


def _model_row(team):
    try:
        r = P.state.loc[team]
    except KeyError:
        return None
    return {"elo": round(float(r["elo"]), 1),
            "form5_pts": round(float(r["form5_pts"]), 2),
            "form5_gf": round(float(r["form5_gf"]), 2),
            "form5_ga": round(float(r["form5_ga"]), 2),
            "home3_pts": round(float(r["home3_pts"]), 2),
            "away3_pts": round(float(r["away3_pts"]), 2),
            "matches": int(r["matches"]),
            "last_date": str(r["last_date"]),
            "league": LEAGUE_NAMES.get(r["league"], r["league"])}


def _expected_goals(home, away):
    """الأهداف المتوقعة من قوة هجوم ودفاع الفريقين (متوسط آخر 5 ماتشات لكل واحد)."""
    try:
        h, a = P.state.loc[home], P.state.loc[away]
    except KeyError:
        return None
    lam_h = (float(h["form5_gf"]) + float(a["form5_ga"])) / 2.0
    lam_a = (float(a["form5_gf"]) + float(h["form5_ga"])) / 2.0
    return lam_h, lam_a


WEEK_DAYS = 7


@app.get("/api/tow-photos")
def tow_photos():
    """صور تشكيلة الأسبوع (مخزّنة في الريبو، مش لينك خارجي) مع الترخيص والمصدر."""
    return _json_file("players/tow_photos.json", {})


@app.get("/api/monthly-awards")
def monthly_awards():
    """أفضل لاعب في كل دوري من الخمسة الكبرى للشهر اللي خلص، بتقييمنا الشهري."""
    return _json_file("players/monthly_awards.json", {})


@app.get("/api/monthly-awards-photos")
def monthly_awards_photos():
    """صور الفايزين في جائزة الشهر مع الترخيص والمصدر."""
    return _json_file("players/monthly_awards_photos.json", {})


@app.get("/api/week")
def week():
    """أهم ماتشات الأسبوع: ترتيب على قد إيه النسب قريبة + قد إيه الأهداف متوقعة."""
    today = _cairo_today()
    horizon = today + timedelta(days=WEEK_DAYS)
    now = datetime.now(timezone.utc)
    out = []
    for e in _entries():
        d_s, t_s = _cairo_parts(e)
        try:
            d = datetime.strptime(d_s, "%Y-%m-%d").date()
        except ValueError:
            continue
        if not (today <= d < horizon) or e.get("result"):
            continue
        k = _kickoff_utc(e)
        if k is not None and k <= now:
            continue
        p = e.get("p") or []
        if len(p) != 3:
            continue
        xg = _expected_goals(e["home"], e["away"])
        if xg is None:
            continue
        evenness = 1.0 - (max(p) - min(p))
        exp_goals = xg[0] + xg[1]
        goals_factor = min(exp_goals / 4.0, 1.0)
        m = _match(e, d_s, t_s)
        m.update({"evenness": round(evenness, 3),
                  "xg_home": round(xg[0], 2), "xg_away": round(xg[1], 2),
                  "exp_goals": round(exp_goals, 2)})
        out.append(m)
    # الحاجتين بيتقاسوا على ماتشات الأسبوع نفسه (من الأقل للأكتر) عشان يبقوا على نفس المسطرة،
    # وبعدين بياخدوا نفس الوزن بالظبط.
    if out:
        e_lo, e_hi = min(m["evenness"] for m in out), max(m["evenness"] for m in out)
        g_lo, g_hi = min(m["exp_goals"] for m in out), max(m["exp_goals"] for m in out)
        for m in out:
            en = (m["evenness"] - e_lo) / (e_hi - e_lo) if e_hi > e_lo else 0.5
            gn = (m["exp_goals"] - g_lo) / (g_hi - g_lo) if g_hi > g_lo else 0.5
            m["evenness_norm"] = round(en, 3)
            m["goals_norm"] = round(gn, 3)
            m["score"] = round(0.5 * en + 0.5 * gn, 4)
            m["reason"] = "النسب قريبة" if en >= gn else "متوقع أهداف كتير"
    out.sort(key=lambda m: (-m["score"], _comp_rank(m["competition"]), m["competition"], m["date"], m["time"]))
    return {"from": today.isoformat(), "to": (horizon - timedelta(days=1)).isoformat(),
            "basis": "الترتيب على حاجتين بالتساوي: قد إيه النسب التلاتة قريبة، وقد إيه الماتش متوقع فيه أهداف "
                     "حسب هجوم ودفاع الفريقين في آخر 5 ماتشات.",
            "count": min(len(out), 5), "matches": out[:5]}


@app.get("/api/slugs")
def slugs():
    """خريطة اسم الفريق ← السلاج، عشان أي صفحة تعمل لينك لصفحة الفريق."""
    return JSONResponse(_teams_index(), headers={"Cache-Control": "public, max-age=600"})


@app.get("/api/team")
def team(slug: str):
    _teams_index()
    name = _SLUG_TEAM.get(slug)
    if not name:
        raise HTTPException(status_code=404, detail="مفيش صفحة للفريق ده")
    rows = []
    for e in _entries():
        if name not in (e["home"], e["away"]):
            continue
        d_s, t_s = _cairo_parts(e)
        m = _match(e, d_s, t_s)
        m["is_home"] = e["home"] == name
        rows.append(m)
    rows.sort(key=lambda m: (m["date"], m["time"]))
    settled = [m for m in rows if m.get("result")]
    upcoming = [m for m in rows if not m.get("result") and m["status"] in ("upcoming", "started")]
    form = (_read_json("form.json") or {}).get("teams", {}).get(name)
    if form:
        form = [dict(f, opp_slug=_team_slug(P.resolve(f["opp"]) or f["opp"])) for f in form]
    return {"team": name, "slug": slug, "model": _model_row(name),
            "form": form, "upcoming": upcoming, "settled": settled,
            "record": {"settled": len(settled),
                       "hits": sum(1 for m in settled if m["result"]["res"] == m["pick"])}}


def _status(e, now_utc):
    if e.get("result"):
        return "finished"
    state = e.get("state")
    if state in ("postponed", "abandoned", "canceled", "suspended"):
        return state
    k = _kickoff_utc(e)
    if k is None:
        return "upcoming"
    return "started" if k <= now_utc else "upcoming"


def _comp_slug(name):
    """سلاج صفحة المسابقة لو ليها جدول محفوظ، غير كده None (مفيش لينك لصفحة مش موجودة)."""
    for slug, t in ((_read_json("tables.json") or {}).get("competitions") or {}).items():
        if t.get("name_ar") == name and t.get("rows"):
            return slug
    return None


def _match(e, cdate, ctime):
    k = _kickoff_utc(e)
    return {"date": cdate, "time": ctime, "tz": "Africa/Cairo",
            "kickoff_utc": k.strftime("%Y-%m-%dT%H:%M:%SZ") if k else None,
            "verified": e.get("verified", True) is not False,
            "competition": e["competition"], "competition_slug": _comp_slug(e["competition"]), "home": e["home"], "away": e["away"], "p": e["p"],
            "home_slug": _team_slug(e["home"]), "away_slug": _team_slug(e["away"]),
            "pick": e.get("pick"), "result": e.get("result"),
            "status": _status(e, datetime.now(timezone.utc)),
            "conf": _conf(e["home"], e["away"], e["p"], e["competition"], e["date"])}


@app.get("/api/feed")
def feed(min_matches: int = 4):
    """الصفحة الرئيسية: ماتشات النهاردة، ولو أقل من min_matches بنكمّل بالأيام اللي بعده.
    جوه كل يوم: القادمة الأول، وبعدين اللي بدأت/خلصت."""
    ents = _entries()
    today_d = _cairo_today()
    today_s = today_d.isoformat()
    tomorrow_s = (today_d + timedelta(days=1)).isoformat()
    rows = [(lambda p: (p[0], p[1], e))(_cairo_parts(e)) for e in ents]
    days_all = sorted({r[0] for r in rows})
    if not days_all:
        return {"today": today_s, "days": [], "prev": None, "next": None, "error": "data_unavailable"}
    min_matches = max(1, min(min_matches, 12))
    days, total = [], 0
    shown = [d for d in days_all if d >= today_s]
    for d in shown:
        if total >= min_matches:
            break
        ms = [r for r in rows if r[0] == d]
        rank = {"upcoming": 0, "started": 1, "finished": 2}
        items = [_match(r[2], r[0], r[1]) for r in ms]
        items.sort(key=lambda x: (rank.get(x["status"], 3), COMP_ORDER.get(x["competition"], 9), x["time"], x["home"]))
        label = "النهاردة" if d == today_s else ("بكرة" if d == tomorrow_s else "")
        days.append({"date": d, "label": label, "matches": items})
        total += len(items)
    prev = [d for d in days_all if d < today_s]
    nxt = [d for d in days_all if d > (days[-1]["date"] if days else today_s)]
    return {"today": today_s, "days": days, "prev": prev[-1] if prev else None, "next": nxt[0] if nxt else None}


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
    line = CONF.short_line(_conf(h, a, p, league, d))
    png = card.render(h, a, league, d, t, p, format, line)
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


_PINDEX = None
_COMP_AR = {"GB1": "الدوري الإنجليزي", "ES1": "الدوري الإسباني", "IT1": "الدوري الإيطالي",
            "L1": "الدوري الألماني", "FR1": "الدوري الفرنسي"}


def _pindex():
    global _PINDEX
    if _PINDEX is None:
        d = _read_json("players/index.json") or {"cols": [], "rows": []}
        cols = d.get("cols") or []
        rows = [dict(zip(cols, r)) for r in d.get("rows") or []]
        _PINDEX = {"rows": rows, "by_pid": {}, "note": d.get("note", ""), "min_minutes": d.get("min_minutes")}
        for r in rows:
            _PINDEX["by_pid"].setdefault(r["pid"], []).append(r)
    return _PINDEX


@app.get("/api/player")
def player_data(pid: int):
    """بيانات لاعب واحد موسم بموسم من فهرسنا (Transfermarkt)."""
    idx = _pindex()
    rows = idx["by_pid"].get(pid)
    if not rows:
        raise HTTPException(status_code=404, detail="اللاعب مش في الفهرس")
    rows = sorted(rows, key=lambda r: r["season"])
    cards = {c["pid"]: c for c in ((_read_json("players/cards.json") or {}).get("rows") or [])}
    c = cards.get(pid) or {}
    return JSONResponse({
        "pid": pid, "name": rows[-1]["name"], "name_ar": c.get("name_ar", ""),
        "note": idx["note"], "min_minutes": idx["min_minutes"],
        "seasons": [{"season": r["season"], "comp": r["comp"], "comp_ar": _COMP_AR.get(r["comp"], r["comp"]),
                     "club": r["club"], "mins": r["mins"], "goals": r["goals"], "assists": r["assists"],
                     "rating": r["rating"], "rank": r["rank"], "apps": r["apps"]} for r in rows],
    }, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/player-card/{pid}.png")
def player_card_image(pid: int):
    """كارت مشاركة 1080x1350 للاعب، بيتولّد من أرقامنا."""
    idx = _pindex()
    rows = idx["by_pid"].get(pid)
    if not rows:
        raise HTTPException(status_code=404, detail="اللاعب مش في الفهرس")
    r = sorted(rows, key=lambda x: x["season"])[-1]
    cards = {c["pid"]: c for c in ((_read_json("players/cards.json") or {}).get("rows") or [])}
    ar = (cards.get(pid) or {}).get("name_ar", "")
    import io
    from PIL import Image
    import importlib.util
    spec = importlib.util.spec_from_file_location("mpc", str(ROOT / "scripts" / "make_player_cards.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    img = mod.render({"name": r["name"], "name_ar": ar, "club": r["club"], "season": r["season"],
                      "goals": r["goals"], "assists": r["assists"], "mins": r["mins"], "rating": r["rating"]})
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/player/{pid}")
def player_page(pid: int):
    return _static_page("player.html")


@app.get("/players")
def players_page():
    return FileResponse(ROOT / "api" / "static" / "players.html")


@app.get("/ballon-dor")
def ballon_dor_page():
    """صاحب البلندور — نفس الصفحة، والرابط ده هو اللي في القائمة."""
    return FileResponse(ROOT / "api" / "static" / "players.html")


@app.get("/api/players")
def players_data():
    """معادلة الكرة الذهبية: ترتيبنا مقابل التصويت الحقيقي (data/ballon_dor.json)."""
    data = _read_json("ballon_dor.json")
    if data is None:
        return JSONResponse({"seasons": [], "error": "data_unavailable"}, headers={"Cache-Control": "no-store"})
    data["pick_2027"] = _read_json("players/pick_2027.json")
    return JSONResponse(data, headers={"Cache-Control": "public, max-age=600"})


@app.get("/api/award-picks")
def award_picks_data():
    """توقعات صاحب الكرة الذهبية 2027-2031 (data/players/picks_2027_2031.json)."""
    d = _read_json("players/picks_2027_2031.json")
    if d is None:
        return JSONResponse({"years": [], "error": "data_unavailable"}, headers={"Cache-Control": "no-store"})
    return JSONResponse(d, headers={"Cache-Control": "public, max-age=600"})


@app.get("/formations")
def formations_page():
    """التشكيلات: أفضل ١١ في ماتشات الأسبوع (data/players/team_of_week.json)."""
    return _static_page("team-of-week.html")


@app.get("/team-of-week")
def team_of_week_page():
    """الرابط القديم بيفضل شغال — الصفحة اسمها التشكيلات."""
    return _static_page("team-of-week.html")


@app.get("/faces/{name}")
def face_file(name: str):
    """صور اللاعبين (api/static/faces). الصور صغيرة وبتتحمّل مرة واحدة، فكاش أسبوع."""
    if "/" in name or not (name.endswith(".jpg") or name.endswith(".png")):
        raise HTTPException(status_code=404, detail="not found")
    is_png = name.endswith(".png")
    p = ROOT / "api" / "static" / "faces" / name
    if p.is_file():
        return FileResponse(p, media_type="image/png" if is_png else "image/jpeg",
                            headers={"Cache-Control": "public, max-age=604800"})
    # الصورة بتتقرا من نفس النسخة اللي faces.json بيتقرا منها (جيتهاب main):
    # كده مستحيل البيانات تقول فيه صورة والملف مش موجود في النسخة اللي شغّالة.
    try:
        req = urllib.request.Request(FACES_RAW + name, headers={"User-Agent": "el-shabka-raw"})
        with urllib.request.urlopen(req, timeout=5) as r:
            blob = r.read()
        if blob[:3] == b"\xff\xd8\xff" or blob[:8] == b"\x89PNG\r\n\x1a\n":
            return Response(content=blob, media_type="image/png" if is_png else "image/jpeg",
                            headers={"Cache-Control": "public, max-age=604800"})
    except Exception:
        pass
    raise HTTPException(status_code=404, detail="not found")


@app.get("/awards")
def awards_page():
    """الجوايز: أحسن لاعب في الجولة والشهر والموسم لكل دوري (data/players/player_awards.json)."""
    return _static_page("awards.html")


@app.get("/api/player-awards")
def player_awards_data():
    d = _read_json("players/player_awards.json")
    if d is None:
        return JSONResponse({"leagues": [], "error": "data_unavailable"}, headers={"Cache-Control": "no-store"})
    return JSONResponse(d, headers={"Cache-Control": "public, max-age=600"})


@app.get("/transfer")
def transfer_page():
    """الانتقالات: نسبة بقاء كل لاعب ونسبة كل نادي ممكن يروحه (data/transfer.json)."""
    return _static_page("transfer.html")


@app.get("/api/transfer")
def transfer_data():
    d = _read_json("transfer.json")
    if d is None:
        return JSONResponse({"players": [], "error": "data_unavailable"}, headers={"Cache-Control": "no-store"})
    return JSONResponse(d, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/formations")
def formations_data():
    """أحسن ١١: تشكيلة الجولة الحالية وتشكيلة الموسم لكل دوري (data/players/formations.json)."""
    d = _read_json("players/formations.json")
    if d is None:
        return JSONResponse({"leagues": [], "error": "data_unavailable"}, headers={"Cache-Control": "no-store"})
    return JSONResponse(d, headers={"Cache-Control": "public, max-age=600"})


@app.get("/api/faces")
def faces_index():
    """فهرس صور اللاعبين: الاسم -> ملف الصورة وترخيصها (data/players/faces.json)."""
    d = _read_json("players/faces.json")
    if d is None:
        return JSONResponse({}, headers={"Cache-Control": "public, max-age=3600"})
    return JSONResponse(d, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/team-of-week")
def team_of_week_data():
    d = _read_json("players/team_of_week.json")
    if d is None:
        return JSONResponse({"xi": [], "error": "data_unavailable"}, headers={"Cache-Control": "no-store"})
    return JSONResponse(d, headers={"Cache-Control": "public, max-age=600"})


@app.get("/parallel")
def parallel_page():
    return FileResponse(ROOT / "api" / "static" / "parallel.html")


@app.get("/api/parallel")
def parallel():
    return _json_file("parallel.json", {"scenarios": [], "error": "data_unavailable"})


@app.get("/api/parallel-card")
def parallel_card(id: str, format: str = "square", download: int = 0):
    """كارت مشاركة لسيناريو عالم موازٍ (من data/parallel.json)."""
    import card
    if format not in ("story", "square"):
        raise HTTPException(status_code=400, detail="format لازم story أو square")
    data = _read_json("parallel.json") or {}
    sc = next((x for x in data.get("scenarios", []) if x.get("id") == id), None)
    if not sc:
        raise HTTPException(status_code=404, detail="السيناريو ده مش موجود (ممكن يكون اتحدّث)")
    headers = {"Cache-Control": "public, max-age=600"}
    if download:
        headers["Content-Disposition"] = f"attachment; filename=el-shabka-parallel-{id}-{format}.png"
    return Response(card.render_parallel(sc, format), media_type="image/png", headers=headers)


@app.get("/api/simulation")
def simulation():
    """محاكاة باقي الموسم (data/simulation.json بيتبني بـ scripts/build_simulation.py)."""
    return _json_file("simulation.json", {"leagues": [], "skipped": [], "error": "data_unavailable"})


# الترتيب المتوقع: إسقاط نهاية الموسم للدوريات الخمسة الكبرى من محاكاة الموسم (بتتجدد يومي مع الرتريين).
_PROJECTION_LEAGUES = ["E0", "SP1", "I1", "D1", "F1"]
_PROJECTION_NOT = [{"name": "دوري أبطال أوروبا", "reason": "مرحلة الدوري فيه بجدول ماتشات جزئي مش دوري كامل، فطريقة المحاكاة بتاعتنا مش بتنطبق عليه لسه"},
                   {"name": "الدوري المصري", "reason": "الموديل مش مغطيه أصلًا، فمفيش إسقاط نقدر نعمله من غير ما نخترع أرقام"}]


@app.get("/api/projection")
def projection():
    """إسقاط الترتيب النهائي: نقاط متوقعة ومدى، واحتمالات اللقب/أول 4/الهبوط، وصعوبة الماتشات الباقية.
    ده إسقاط من الموديل، مش سجل ولا توقع مُسجل: مبيتكتبش في record.json أبد."""
    data = _read_json("simulation.json") or {}
    _teams_index()
    out = []
    for lg in data.get("leagues", []):
        if lg.get("code") not in _PROJECTION_LEAGUES:
            continue
        teams = []
        for t in lg.get("teams", []):
            res = P.resolve(t["team"])
            shown = res or t["team"]
            teams.append({"team": shown, "slug": _team_slug(shown) if res else None,
                          "pts": t["pts"], "exp_pts": t["exp_pts"], "exp_lo": t.get("exp_pts_p10"),
                          "exp_hi": t.get("exp_pts_p90"), "exp_rank": t.get("exp_rank"),
                          "title": t["title"], "top4": t["top4"], "rel": t["rel"],
                          "rem_hard": t.get("rem_hard"), "rem_n": t.get("rem_n")})
        teams.sort(key=lambda x: (x["exp_rank"] if x["exp_rank"] is not None else 99))
        out.append({"code": lg["code"], "name": lg["name"], "relegation_spots": lg.get("relegation_spots", 0),
                    "remaining_matches": lg.get("remaining_matches"), "results_through": lg.get("results_through"),
                    "teams": teams})
    return JSONResponse({"generated": data.get("generated"), "sims": data.get("sims"),
                         "leagues": out, "not_projected": _PROJECTION_NOT},
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/projection")
def projection_page():
    return _static_page("projection.html")


@app.get("/shell.js")
def shell_js():
    return FileResponse(ROOT / "api" / "static" / "shell.js", media_type="application/javascript",
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/predict")
def predict_page():
    return FileResponse(ROOT / "api" / "static" / "index.html")


def _static_page(name):
    return FileResponse(ROOT / "api" / "static" / name, headers={"Cache-Control": "public, max-age=300"})


@app.get("/privacy")
def privacy_page():
    return _static_page("privacy.html")


@app.get("/terms")
def terms_page():
    return _static_page("terms.html")


@app.get("/contact")
def contact_page():
    return _static_page("contact.html")


@app.get("/week")
def week_page():
    return _static_page("week.html")


@app.get("/standings")
def standings_page():
    return _static_page("standings.html")


@app.get("/team/{slug}")
def team_page(slug: str):
    _teams_index()
    if slug not in _SLUG_TEAM:
        raise HTTPException(status_code=404)
    return _static_page("team.html")


# ---------------------------------------------------------------- صفحات المسابقات + جداول الترتيب
def _standings_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("standings", str(ROOT / "scripts" / "standings.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_STANDINGS = None


def _tables():
    """الجداول الحية من ESPN (بعد الفحص)، ولو فشلت بنرجع آخر لقطة محفوظة ونقول إنها لقطة."""
    global _STANDINGS
    if _STANDINGS is None:
        _STANDINGS = _standings_module()
    snap = (_read_json("tables.json") or {}).get("competitions") or {}
    return _STANDINGS.live(snap), _STANDINGS


@app.get("/api/competitions")
def competitions():
    """المسابقات اللي ليها صفحة: بس اللي جدولها صالح دلوقتي."""
    tabs, S = _tables()
    return JSONResponse([{"slug": k, "name": v["name_ar"]} for k, v in tabs.items()],
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/standings")
def standings_all():
    """كل الجداول في رد واحد لصفحة الترتيب، متجمعة: الدوري المصري، الكبار الخمسة، أوروبا.
    اللي مفيهوش جدول صالح ولا لقطة محفوظة بيتقال إنه مش متاح بدل ما نعرض حاجة غلط."""
    tabs, S = _tables()
    _teams_index()
    groups = []
    for gname in S.GROUP_ORDER:
        boxes = []
        for slug, c in S.COMPETITIONS.items():
            if c["group"] != gname:
                continue
            t = tabs.get(slug)
            box = {"slug": slug, "name": c["ar"], "covered": bool(c["covered"]), "available": False,
                   "season": None, "source": None, "updated": None, "from_snapshot": False, "rows": []}
            if t and t.get("rows"):
                rows = []
                for r in t["rows"]:
                    res = P.resolve(r["team"]) if c["covered"] else None
                    shown = res or r["team"]
                    rows.append({"rank": r["rank"], "team": shown, "slug": _team_slug(shown) if res else None,
                                 "gp": r["gp"], "gf": r["gf"], "ga": r["ga"], "pts": r["pts"]})
                try:
                    fa = datetime.strptime(t["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(_cairo_zone())
                    upd = {"date": fa.date().isoformat(), "time": fa.strftime("%H:%M")}
                except Exception:  # noqa: BLE001
                    upd = None
                box.update(available=True, season=t.get("season"), source=t.get("source", "ESPN"),
                           updated=upd, from_snapshot=bool(t.get("from_snapshot")), rows=rows)
            boxes.append(box)
        groups.append({"group": gname, "boxes": boxes})
    return JSONResponse({"groups": groups}, headers={"Cache-Control": "public, max-age=120"})


@app.get("/api/competition")
def competition(slug: str):
    tabs, S = _tables()
    t = tabs.get(slug)
    if not t:
        raise HTTPException(status_code=404, detail="مفيش صفحة للمسابقة دي")
    name = t["name_ar"]
    _teams_index()
    rows = []
    for r in t["rows"]:
        res = P.resolve(r["team"])
        shown = res or r["team"]
        rows.append(dict(r, team=shown, slug=_team_slug(shown) if res else None))
    ms = []
    for e in _entries():
        if e["competition"] != name:
            continue
        d_s, t_s = _cairo_parts(e)
        ms.append(_match(e, d_s, t_s))
    ms.sort(key=lambda m: (m["date"], m["time"]))
    up = [m for m in ms if not m.get("result") and m["status"] in ("upcoming", "started")]
    if up:
        d0 = datetime.strptime(up[0]["date"], "%Y-%m-%d").date()
        up = [m for m in up if (datetime.strptime(m["date"], "%Y-%m-%d").date() - d0).days <= 3]
    settled = [m for m in ms if m.get("result")][-6:][::-1]
    try:
        fa = datetime.strptime(t["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(_cairo_zone())
        upd = {"date": fa.date().isoformat(), "time": fa.strftime("%H:%M")}
    except Exception:  # noqa: BLE001
        upd = None
    gps = [r["gp"] for r in rows]
    covered = bool(S.COMPETITIONS.get(slug, {}).get("covered"))
    return JSONResponse({"slug": slug, "name": name, "covered": covered, "season": t.get("season"),
                         "source": t.get("source", "ESPN"),
                         "updated": upd, "from_snapshot": bool(t.get("from_snapshot")),
                         "gp_min": min(gps), "gp_max": max(gps), "rows": rows, "upcoming": up, "settled": settled},
                        headers={"Cache-Control": "public, max-age=120"})


@app.get("/competition/{slug}")
def competition_page(slug: str):
    tabs, S = _tables()
    if slug not in tabs:
        raise HTTPException(status_code=404)
    return _static_page("competition.html")



@app.get("/og.png")
def og_image():
    return FileResponse(ROOT / "assets" / "og.png", media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


_SITE = "https://el-shabka-predictions-api.vercel.app"
_PAGES = ["/", "/predict", "/record", "/week", "/simulation", "/parallel", "/standings", "/projection", "/privacy", "/terms", "/contact"]


@app.get("/robots.txt")
def robots():
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: " + _SITE + "/sitemap.xml\n", media_type="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    paths = list(_PAGES) + ["/team/" + sl for sl in sorted(_teams_index().values())] + ["/competition/" + k for k in _tables()[0]]
    body = "".join(f"<url><loc>{_SITE}{p}</loc></url>" for p in paths)
    return Response('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + body + "</urlset>",
                    media_type="application/xml")
