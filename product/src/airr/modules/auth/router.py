"""Session authentication endpoints, reauth, and admin-only account management."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from ...core.contracts import Page, SessionContext, UserView
from ...core.dependencies import (
    auth_admin,
    auth_admin_reauth,
    auth_reviewer,
    get_session_factory,
    get_settings,
)
from ...core.limits import consume_limit
from ...core.problem import APIProblem
from ..audit.models import AuditEvent
from .service import (
    change_own_password,
    create_user,
    disable_user,
    enable_user,
    get_or_recover_csrf,
    list_users,
    login,
    reauthenticate_session,
    revoke_session,
    revoke_user_sessions,
)

router = APIRouter()


class LoginData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=4, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class NewUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=4, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    role: str


class ReauthPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=12, max_length=128)


class VersionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)


def _get_csrf_secret(request: Request) -> str:
    settings = request.app.state.settings
    return settings.csrf_keys[settings.csrf_key_id]


@router.post("/auth/login", response_model=SessionContext)
def sign_in(
    payload: LoginData, request: Request, response: Response, sf=Depends(get_session_factory)
):
    origin = request.headers.get("origin")
    if not origin or origin == "null" or origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise APIProblem(403, "FORBIDDEN", "Untrusted origin")
    csrf_secret = _get_csrf_secret(request)
    settings = request.app.state.settings
    consume_limit(sf, settings.protection_key, "login-ip", request.client.host, 30, 300)
    raw, csrf, principal = login(
        sf,
        payload.email,
        payload.password,
        csrf_secret=csrf_secret,
        csrf_key_id=settings.csrf_key_id,
    )
    response.set_cookie(
        settings.session_cookie,
        raw,
        httponly=True,
        secure=request.app.state.settings.cookie_secure,
        samesite="lax",
        max_age=8 * 60 * 60,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"role": principal.role, "user_id": principal.id, "csrf_token": csrf}


@router.get("/auth/context", response_model=SessionContext)
def context(
    request: Request,
    response: Response,
    principal=Depends(auth_reviewer),
    sf=Depends(get_session_factory),
):
    if principal.method != "session":
        raise APIProblem(403, "FORBIDDEN", "Browser session required")
    settings = request.app.state.settings
    csrf = get_or_recover_csrf(sf, request.cookies[settings.session_cookie], settings.csrf_keys)
    response.headers["Cache-Control"] = "no-store"
    return {
        "role": principal.role,
        "csrf_token": csrf,
        "user_id": principal.id,
        "trace_id": getattr(request.state, "trace_id", None),
    }


@router.post("/auth/reauth")
def reauth_endpoint(
    payload: ReauthPayload,
    request: Request,
    principal=Depends(auth_reviewer),
    sf=Depends(get_session_factory),
):
    if principal.method != "session":
        raise APIProblem(403, "FORBIDDEN", "Browser session required")
    settings = request.app.state.settings
    consume_limit(sf, settings.protection_key, "reauth", principal.id, 5, 300)
    raw_token = request.cookies.get(settings.session_cookie)
    expires = reauthenticate_session(sf, raw_token, principal.id, payload.password)
    return {
        "reauthenticated_until": expires.isoformat(),
        "trace_id": getattr(request.state, "trace_id", None),
    }


@router.post("/auth/logout")
def sign_out(
    request: Request,
    response: Response,
    principal=Depends(auth_reviewer),
    sf=Depends(get_session_factory),
):
    if principal.method != "session":
        raise APIProblem(403, "FORBIDDEN", "Browser session required")
    revoke_session(sf, request.cookies.get(request.app.state.settings.session_cookie))
    response.delete_cookie(
        request.app.state.settings.session_cookie,
        path="/",
        secure=request.app.state.settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": "logged_out"}


@router.post("/api/v1/users", status_code=201)
def add_user(
    payload: NewUser,
    request: Request,
    principal=Depends(auth_admin_reauth),
    sf=Depends(get_session_factory),
):
    try:
        with sf.begin() as db:
            user = create_user(db, payload.email, payload.password, payload.role)
            user_id, role = user.id, user.role
            db.add(
                AuditEvent(
                    request_id=None,
                    event_type="USER_CREATED",
                    actor_type="admin",
                    actor_id=principal.id,
                    trace_id=request.state.trace_id,
                    new_status="ENABLED",
                )
            )
    except ValueError:
        raise APIProblem(422, "INVALID_INPUT", "Invalid user credentials or role") from None
    except IntegrityError:
        raise APIProblem(409, "ALREADY_EXISTS", "User account already exists") from None
    return {
        "id": user_id,
        "email": payload.email,
        "role": role,
        "enabled": True,
        "version": 0,
        "trace_id": request.state.trace_id,
    }


@router.get("/api/v1/users", response_model=Page[UserView])
def users(principal=Depends(auth_admin), sf=Depends(get_session_factory)):
    return list_users(sf)


@router.post("/api/v1/users/{user_id}/disable")
def disable_account(
    user_id: str,
    request: Request,
    payload: VersionPayload,
    principal=Depends(auth_admin_reauth),
    sf=Depends(get_session_factory),
):
    return disable_user(
        sf,
        user_id,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
        expected_version=payload.expected_version,
    )


@router.post("/api/v1/users/{user_id}/enable")
def enable_account(
    user_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    sf=Depends(get_session_factory),
):
    return enable_user(
        sf,
        user_id,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
        expected_version=payload.expected_version,
    )


@router.post("/api/v1/users/{user_id}/revoke-sessions")
def revoke_sessions_endpoint(
    user_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    sf=Depends(get_session_factory),
):
    return revoke_user_sessions(
        sf,
        user_id,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
        expected_version=payload.expected_version,
    )


class PasswordChangeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


@router.post("/auth/password")
def change_password(
    payload: PasswordChangeInput,
    request: Request,
    principal=Depends(auth_reviewer),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    if principal.method != "session":
        raise APIProblem(
            403, "HUMAN_SESSION_REQUIRED", "Changing a password requires a human session"
        )
    consume_limit(sf, settings.protection_key, "auth-password", principal.id, 10, 900)
    raw_token = request.cookies.get(settings.session_cookie)
    return change_own_password(
        sf,
        raw_token,
        principal.id,
        payload.current_password,
        payload.new_password,
        trace_id=request.state.trace_id,
    )
