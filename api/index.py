# -*- coding: utf-8 -*-
"""TEMP probe v4: echoes what the runtime sees."""
import json


async def app(scope, receive, send):
    info = {
        "v": "v4-probe",
        "type": scope.get("type"),
        "path": scope.get("path"),
        "raw_path": (scope.get("raw_path") or b"").decode("utf-8", "replace"),
        "query_string": (scope.get("query_string") or b"").decode("utf-8", "replace"),
        "root_path": scope.get("root_path"),
        "headers": {k.decode(): v.decode("utf-8", "replace") for k, v in (scope.get("headers") or [])
                    if k.decode().lower() in ("host", "x-forwarded-uri", "x-vercel-id", "x-matched-path", "x-original-url", "x-rewrite-url", "x-forwarded-path")},
    }
    body = json.dumps(info, ensure_ascii=False).encode()
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": body})
