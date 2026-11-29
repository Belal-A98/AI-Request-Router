"""Same-origin local web console and a typed API for the public sample."""

import hmac
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .auth import Auth
from .contracts import Decision, Intake, Sample, SavePolicy, Version
from .store import Conflict, Missing, Store

COOKIE = "airr_showcase_session"


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=128)


class Preview(Version):
    sample: Sample


def create_app(path: Path, password: str):
    app = FastAPI(title="AIRR engineering showcase", docs_url=None, redoc_url=None)
    store, auth = Store(path), Auth(password)
    static = Path(__file__).parent / "static"
    app.state.store = store

    def session(request: Request):
        value = auth.session(request.cookies.get(COOKIE))
        if not value:
            raise HTTPException(401, "Sign in to continue.")
        return value

    def mutation(request: Request, value: Annotated[dict, Depends(session)]):
        if not hmac.compare_digest(request.headers.get("X-CSRF-Token", ""), value["csrf"]):
            raise HTTPException(403, "Missing or invalid CSRF token.")
        return value

    @app.middleware("http")
    async def guards(request, call_next):
        # DNS-rebinding protection for a deliberately loopback-only development server.
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            return JSONResponse({"detail": "Use the loopback address."}, status_code=403)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("origin", "").rstrip("/") != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail": "Untrusted origin."}, status_code=403)
            if len(await request.body()) > 65536:
                return JSONResponse({"detail": "Request exceeds 64 KiB."}, status_code=413)
        response = await call_next(request)
        response.headers.update(
            {
                "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            }
        )
        return response

    @app.exception_handler(Conflict)
    async def conflict_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(Missing)
    async def missing_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request, exc):
        # Framework validation details can include the submitted password or body.
        return JSONResponse(
            {"detail": "Input validation failed. Check field lengths and permitted values."},
            status_code=422,
        )

    @app.get("/health")
    def health():
        return {
            "status": "ready",
            "edition": "public-showcase",
            "classifier": "deterministic-rules",
        }

    @app.post("/api/login")
    def login(data: Login, request: Request):
        token, value = auth.login(data.password, request.client.host)
        if not token:
            raise HTTPException(
                429 if value == "limited" else 401,
                "Sign-in failed. Check the password or retry later.",
            )
        response = JSONResponse({"csrf": value["csrf"]})
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=1800)
        return response

    @app.get("/api/session")
    def context(value: Annotated[dict, Depends(session)]):
        return {"csrf": value["csrf"]}

    @app.post("/api/logout")
    def logout(request: Request, value: Annotated[dict, Depends(mutation)]):
        auth.logout(request.cookies.get(COOKIE))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE)
        return response

    @app.get("/api/overview", dependencies=[Depends(session)])
    def overview():
        return store.overview()

    @app.get("/api/requests", dependencies=[Depends(session)])
    def requests(
        state: Literal["PENDING_REVIEW", "COMPLETED", "REJECTED"] | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        return store.listing(state, limit, offset)

    @app.post("/api/requests", status_code=201, dependencies=[Depends(mutation)])
    def create(data: Intake):
        return store.create(data)

    @app.get("/api/requests/{request_id}", dependencies=[Depends(session)])
    def detail(request_id: str):
        return store.detail(request_id)

    @app.post("/api/requests/{request_id}/decision", dependencies=[Depends(mutation)])
    def decide(request_id: str, data: Decision):
        return store.decide(request_id, data)

    @app.get("/api/events", dependencies=[Depends(session)])
    def events():
        return {"items": store.events()}

    @app.get("/api/policy", dependencies=[Depends(session)])
    def policy():
        return store.policy()

    @app.put("/api/policy", dependencies=[Depends(mutation)])
    def save(data: SavePolicy):
        return store.save_policy(data.expected_version, data.document)

    @app.post("/api/policy/preview")
    def preview(data: Preview, value: Annotated[dict, Depends(mutation)]):
        return store.preview(data.expected_version, data.sample, value["actor"], time.time())

    @app.post("/api/policy/activate")
    def activate(data: Version, value: Annotated[dict, Depends(mutation)]):
        return store.set_active(data.expected_version, value["actor"], time.time(), True)

    @app.post("/api/policy/pause")
    def pause(data: Version, value: Annotated[dict, Depends(mutation)]):
        return store.set_active(data.expected_version, value["actor"], time.time(), False)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(static / "index.html")

    app.mount("/static", StaticFiles(directory=static), name="static")
    return app
