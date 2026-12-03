# -*- coding: utf-8 -*-
"""
api/index.py — نقطة دخول Vercel
==============================
Vercel بيدوّر على متغير اسمه `app` جوه أي ملف في مجلد api/ ويشغّله كـ ASGI.
الملف ده بس بيوصّل التطبيق الحقيقي اللي في api/main.py، فالكود يفضل واحد
في كل مكان (لوكال، Render، Vercel).
"""

import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from api.main import app  # noqa: E402,F401
except Exception:  # pragma: no cover - بيظهر بس لو حصلت مشكلة في التحميل
    _err = traceback.format_exc()

    async def app(scope, receive, send):  # type: ignore[no-redef]
        body = ("EL SHABKA import failed\n\n" + _err).encode()
        await send({"type": "http.response.start", "status": 500,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
        await send({"type": "http.response.body", "body": body})
