# -*- coding: utf-8 -*-
"""Temporary diagnostic probe (EL SHABKA). Replaced once the deploy is healthy."""
import json
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
info = {"python": sys.version.split()[0], "root": str(ROOT), "cwd": os.getcwd()}

try:
    import numpy
    import pandas
    import fastapi
    info["deps"] = {"numpy": numpy.__version__, "pandas": pandas.__version__,
                    "fastapi": fastapi.__version__}
except Exception:
    info["deps_error"] = traceback.format_exc()[-900:]

try:
    files = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file()]
    info["files"] = sorted(files)[:80]
except Exception:
    info["files_error"] = traceback.format_exc()[-400:]

try:
    from api.main import app as _real_app  # noqa: F401
    info["app_import"] = "ok"
except Exception:
    info["app_import"] = traceback.format_exc()[-1600:]


async def app(scope, receive, send):
    body = json.dumps(info, ensure_ascii=False, indent=1).encode()
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"application/json; charset=utf-8")]})
    await send({"type": "http.response.body", "body": body})
