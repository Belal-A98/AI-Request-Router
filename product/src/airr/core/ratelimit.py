"""Shared protection and response headers; unavailable protection fails closed."""

import uuid

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .limits import consume_limit
from .problem import APIProblem


class SecurityAndRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request.state.trace_id = getattr(request.state, "trace_id", None) or str(uuid.uuid4())
        if request.url.path.startswith(("/api/", "/auth/")):
            identity = request.client.host if request.client else "unknown"
            settings = request.app.state.settings
            try:
                await run_in_threadpool(
                    consume_limit,
                    request.app.state.sf,
                    settings.protection_key,
                    "anonymous",
                    identity,
                    120,
                    60,
                )
                response = await call_next(request)
            except APIProblem as exc:
                response = JSONResponse(
                    status_code=exc.status,
                    headers=exc.headers,
                    content={
                        "error": {"code": exc.code, "message": exc.message},
                        "trace_id": getattr(request.state, "trace_id", None),
                    },
                )
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Trace-Id"] = request.state.trace_id
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if request.url.path.startswith(("/auth/", "/api/")):
            response.headers["Cache-Control"] = "no-store"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response
