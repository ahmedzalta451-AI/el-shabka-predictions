# -*- coding: utf-8 -*-
"""
api/index.py — نقطة دخول Vercel
==============================
Vercel بيدوّر على متغير اسمه `app` جوه أي ملف في مجلد api/ ويشغّله كـ ASGI.
الملف ده بس بيوصّل التطبيق الحقيقي اللي في api/main.py، فالكود يفضل واحد
في كل مكان (لوكال، Render، Vercel).
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.main import app  # noqa: E402,F401
