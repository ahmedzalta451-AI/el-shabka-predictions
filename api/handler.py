# -*- coding: utf-8 -*-
"""TEMP probe v5: reports scope + whether the real app imports."""
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

info = {"v": "v5-probe"}
try:
    from api.main import app as _real
    info["import"] = "ok"
except Exception:
    info["import"] = traceback.format_exc()[-1200:]


async def app(scope, receive, send):
    info["path"] = scope.get("path")
    info["query_string"] = (scope.get("query_string") or b"").decode("utf-8", "replace")
    body = json.dumps(info, ensure_ascii=False, indent=1).encode()
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"application/json"), (b"x-el-shabka-probe", b"v5")]})
    await send({"type": "http.response.body", "body": body})
