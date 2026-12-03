# -*- coding: utf-8 -*-
"""
api/index.py — نقطة دخول Vercel
==============================
Vercel بيدوّر على متغير اسمه `app` جوه أي ملف في مجلد api/ ويشغّله كـ ASGI.
الملف ده بيوصّل التطبيق الحقيقي اللي في api/main.py، وبيرجّع المسار الأصلي
للطلب لأن Vercel بيحوّل كل المسارات لـ /api/index (التحويل في vercel.json
بيمرّر المسار الأصلي في ?path=).
"""

import sys
import traceback
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from api.main import app as _real_app
except Exception:  # pragma: no cover - بيظهر بس لو حصلت مشكلة في التحميل
    _err = traceback.format_exc()

    async def app(scope, receive, send):
        body = ("EL SHABKA import failed\n\n" + _err).encode()
        await send({"type": "http.response.start", "status": 500,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
        await send({"type": "http.response.body", "body": body})
else:
    async def _receive_ignore(receive):
        return await receive()

    async def app(scope, receive, send):
        dbg = {}
        async def _send(msg):
            if msg.get("type") == "http.response.start":
                hdrs = list(msg.get("headers") or [])
                hdrs.append((b"x-el-shabka-debug", dbg.get("info", "none").encode()))
                msg = dict(msg); msg["headers"] = hdrs
            await send(msg)
        if scope.get("type") == "http":
            raw_qs = scope.get("query_string", b"").decode("utf-8", "replace")
            if raw_qs:
                params = urllib.parse.parse_qsl(raw_qs, keep_blank_values=True)
                original = None
                kept = []
                for k, v in params:
                    if k == "path" and original is None:
                        original = v
                    else:
                        kept.append((k, v))
                if original is not None:
                    scope = dict(scope)
                    scope["path"] = "/" + original.lstrip("/")
                    scope["raw_path"] = scope["path"].encode()
                    scope["query_string"] = urllib.parse.urlencode(kept).encode()
                    dbg["info"] = "orig=%s path=%s" % (original, scope["path"])
                else:
                    dbg["info"] = "no-path-param qs=%s" % raw_qs
        await _real_app(scope, _receive_ignore(receive), _send)
