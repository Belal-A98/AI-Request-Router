"""FastAPI-only dependency adapters; business services do not import HTTP."""

import hashlib
import hmac
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.exc import SQLAlchemyError

from ..config import Settings
from ..modules.sources.models import Source
from ..modules.sources.service import resolve_source_key
from .limits import consume_limit
from .problem import APIProblem


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session_factory(request: Request):
    return request.app.state.sf


get_db = get_session_factory


def auth_source(request: Request, x_source_key: Annotated[str | None, Header()] = None) -> str:
    if not x_source_key:
        raise APIProblem(401, "UNAUTHENTICATED", "Source authentication required")
    if hmac.compare_digest(x_source_key, get_settings(request).source_key):
        try:
            with request.app.state.sf() as session:
                legacy = session.get(Source, "default")
                if legacy is not None and not legacy.enabled:
                    raise APIProblem(403, "SOURCE_DISABLED", "Source is disabled")
                if legacy is not None and legacy.key_digest not in {
                    "0" * 64,
                    hashlib.sha256(x_source_key.encode()).hexdigest(),
                }:
                    raise APIProblem(401, "UNAUTHENTICATED", "Source credential was rotated")
        except SQLAlchemyError:
            raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Database not ready") from None
        consume_limit(
            request.app.state.sf, get_settings(request).protection_key, "source", "default", 60, 60
        )
        return "default"
    try:
        source = resolve_source_key(request.app.state.sf, x_source_key)
    except SQLAlchemyError:
        raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Database not ready") from None
    if source is None:
        raise APIProblem(401, "UNAUTHENTICATED", "Source authentication required")
    if not source.enabled:
        raise APIProblem(403, "SOURCE_DISABLED", "Source is disabled")
    consume_limit(
        request.app.state.sf, get_settings(request).protection_key, "source", source.id, 60, 60
    )
    return source.id


def _session_principal(request: Request):
    from ..modules.auth.service import get_principal

    return get_principal(
        request.app.state.sf, request.cookies.get(get_settings(request).session_cookie)
    )


def _verify_session_csrf(request: Request, principal):
    if principal.method != "session" or request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    from ..modules.auth.service import verify_csrf

    supplied = request.headers.get("X-CSRF-Token")
    origin = request.headers.get("origin")
    if not origin or origin == "null" or origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise APIProblem(403, "ORIGIN_FAILED", "A matching browser origin is required")
    if not verify_csrf(
        request.app.state.sf, request.cookies.get(get_settings(request).session_cookie), supplied
    ):
        raise APIProblem(403, "CSRF_FAILED", "CSRF validation failed")


def auth_reviewer(request: Request, x_reviewer_key: Annotated[str | None, Header()] = None):
    # The retired shared reviewer credential never grants human read or write access.
    try:
        principal = _session_principal(request)
    except SQLAlchemyError:
        raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Database not ready") from None
    if principal is None:
        raise APIProblem(401, "UNAUTHENTICATED", "Reviewer authentication required")
    if principal.role not in {"reviewer", "admin"}:
        raise APIProblem(403, "FORBIDDEN", "Insufficient role")
    _verify_session_csrf(request, principal)
    return principal


def auth_admin(request: Request):
    try:
        principal = _session_principal(request)
    except SQLAlchemyError:
        raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Database not ready") from None
    if principal is None:
        raise APIProblem(401, "UNAUTHENTICATED", "Login required")
    if principal.role != "admin":
        raise APIProblem(403, "FORBIDDEN", "Administrator required")
    _verify_session_csrf(request, principal)
    return principal


def require_reauth(request: Request, principal):
    if principal.method == "session":
        from ..modules.auth.service import is_session_reauthenticated

        if not is_session_reauthenticated(
            request.app.state.sf, request.cookies.get(get_settings(request).session_cookie)
        ):
            raise APIProblem(
                403, "REAUTH_REQUIRED", "Re-authentication required for sensitive administration"
            )


def auth_admin_reauth(request: Request, principal=Depends(auth_admin)):
    require_reauth(request, principal)
    return principal
