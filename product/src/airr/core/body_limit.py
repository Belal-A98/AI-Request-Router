"""Bound every HTTP request body, including chunked requests without Content-Length."""

import uuid

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from .json_body import decode_object
from .observability import BODY_LIMIT_BYTES


class RequestBodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        trace_id = scope.setdefault("state", {}).setdefault("trace_id", str(uuid.uuid4()))

        async def reject():
            response = JSONResponse(
                status_code=413,
                content={
                    "error": {
                        "code": "BODY_TOO_LARGE",
                        "message": "Maximum body size exceeded",
                    },
                    "trace_id": trace_id,
                },
                headers={"X-Trace-Id": trace_id},
            )
            await response(scope, receive, send)

        content_length = Headers(scope=scope).get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > BODY_LIMIT_BYTES:
                    await reject()
                    return
            except ValueError:
                pass

        parts = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            data = message.get("body", b"")
            total += len(data)
            if total > BODY_LIMIT_BYTES:
                await reject()
                return
            parts.append(data)
            if not message.get("more_body", False):
                break

        delivered = False
        headers = Headers(scope=scope)
        if total and scope.get("method") in {"POST", "PUT", "PATCH"}:
            error = None
            if (
                headers.get("content-encoding")
                or headers.get("content-type", "").split(";")[0].strip() != "application/json"
            ):
                error = (415, "UNSUPPORTED_CONTENT", "Only uncompressed UTF-8 JSON is supported")
            elif not scope.get("path", "").startswith("/api/v1/webhooks/"):
                try:
                    decode_object(b"".join(parts))
                except (UnicodeError, ValueError):
                    error = (422, "INVALID_INPUT", "A JSON object with unique keys is required")
            if error:
                response = JSONResponse(
                    status_code=error[0],
                    content={
                        "error": {"code": error[1], "message": error[2]},
                        "trace_id": trace_id,
                    },
                )
                await response(scope, receive, send)
                return

        async def bounded_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {
                    "type": "http.request",
                    "body": b"".join(parts),
                    "more_body": False,
                }
            return await receive()

        await self.app(scope, bounded_receive, send)
