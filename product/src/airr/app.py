"""Application composition and explicitly scoped browser routes."""

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .core.body_limit import RequestBodyLimitMiddleware
from .core.dependencies import auth_admin
from .core.errors import install_error_handlers
from .core.observability import install_http_middleware
from .core.ratelimit import SecurityAndRateLimitMiddleware
from .db import make_engine, make_session_factory
from .modules.audit.router import router as audit_router
from .modules.auth.router import router as auth_router
from .modules.automation.router import router as automation_router
from .modules.classification.router import router as classification_router
from .modules.delivery.router import router as delivery_router
from .modules.destinations.router import router as destinations_router
from .modules.health.router import router as health_router
from .modules.jobs.router import router as jobs_router
from .modules.requests.router import router as requests_router
from .modules.reviews.router import router as reviews_router
from .modules.sources.router import router as sources_router
from .modules.webhooks.router import router as webhooks_router


def create_app(settings: Settings | None = None, session_factory=None) -> FastAPI:
    settings = settings or Settings.from_env()
    session_factory = session_factory or make_session_factory(make_engine(settings.db_url))
    app = FastAPI(
        title="AI Request Router",
        version="2.0.0",
        description="Human-reviewed routing. Rules are the default; external processing is opt-in.",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings, app.state.sf = settings, session_factory
    install_error_handlers(app)
    install_http_middleware(app)
    app.add_middleware(RequestBodyLimitMiddleware)
    app.add_middleware(SecurityAndRateLimitMiddleware)
    for router in (
        health_router,
        automation_router,
        classification_router,
        requests_router,
        reviews_router,
        webhooks_router,
        auth_router,
        sources_router,
        destinations_router,
        delivery_router,
        jobs_router,
        audit_router,
    ):
        app.include_router(router)

    @app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(auth_admin)])
    def protected_openapi():
        return app.openapi()

    candidates = [
        Path(__file__).resolve().parents[2] / "frontend" / "dist",
        Path("/app/frontend/dist"),
    ]
    dist = next((p for p in candidates if (p / "index.html").is_file()), None)
    if dist:
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="frontend-assets")

        def browser():
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})

        # Unknown /api and /auth routes must remain JSON 404, never a browser fallback.
        for path in (
            "/",
            "/app",
            "/spa",
            "/console",
            "/overview",
            "/dashboard",
            "/login",
            "/inbox",
            "/requests",
            "/requests/{path:path}",
            "/admin/{path:path}",
            "/failures",
            "/demo",
            "/developers",
            "/account",
            "/admin/automation",
            "/admin/providers",
        ):
            app.add_api_route(path, browser, methods=["GET"], include_in_schema=False)
    return app
