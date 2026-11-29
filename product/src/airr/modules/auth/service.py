"""Human authentication, credential checks, session revocation, recoverable CSRF and role policy."""

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import select, update

from ...core.identifiers import now_utc
from ...core.problem import APIProblem
from ...core.transactions import admin_lock
from ..audit.models import AuditEvent
from .models import BrowserSession, User

PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
DUMMY_HASH = PASSWORDS.hash("nonexistent-user-synthetic-only")
SESSION_SECONDS = 8 * 60 * 60
EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,}\Z")
REAUTH_WINDOW_SECONDS = 300


@dataclass(frozen=True)
class Principal:
    id: str | None
    role: str
    method: str


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def derive_csrf(raw_token: str, csrf_secret: str, kid: str = "k1") -> str:
    """DEC-08: Deterministic recoverable CSRF token derived from session token."""
    mac = hmac.new(
        csrf_secret.encode("utf-8"),
        b"airr-csrf-v1." + raw_token.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")


def create_user(db, email: str, password: str, role: str = "reviewer") -> User:
    if hasattr(db, "execute"):
        admin_lock(db)
    normalized = email.strip().casefold()
    if not EMAIL.fullmatch(normalized) or len(normalized) > 254:
        raise ValueError("Invalid email")
    if role not in {"admin", "reviewer"}:
        raise ValueError("Invalid role")
    if not 12 <= len(password) <= 128:
        raise ValueError("Password length must be between 12 and 128 characters")
    user = User(email=normalized, password_hash=PASSWORDS.hash(password), role=role)
    if hasattr(db, "add"):
        db.add(user)
        db.flush()
    elif hasattr(db, "begin"):
        with db.begin() as session:
            session.add(user)
    else:
        with db() as session:
            session.add(user)
            session.commit()
    return user


def authenticate(
    sf, email: str, password: str, csrf_secret: str, csrf_key_id: str = "k1"
) -> tuple[str, str, Principal]:
    email = email.strip().casefold()
    with sf.begin() as db:
        user = db.scalar(select(User).where(User.email == email).with_for_update())
        digest = user.password_hash if user is not None else DUMMY_HASH
        valid = False
        try:
            valid = PASSWORDS.verify(digest, password)
        except (VerifyMismatchError, InvalidHashError):
            pass

        if user is None or not user.enabled:
            raise APIProblem(401, "UNAUTHENTICATED", "Invalid credentials")
        now = now_utc()
        if user.locked_until and _aware(user.locked_until) > now:
            raise APIProblem(429, "RATE_LIMITED", "Try again later")
        if not valid:
            user.failed_attempts += 1
            if user.failed_attempts >= 5:
                user.failed_attempts = 0
                user.locked_until = now + timedelta(minutes=15)
            outcome = None
        else:
            user.failed_attempts = 0
            user.locked_until = None
            token = secrets.token_urlsafe(32)
            csrf_token = derive_csrf(token, csrf_secret)
            db.add(
                BrowserSession(
                    id=_digest(token),
                    user_id=user.id,
                    csrf_digest=_digest(csrf_token),
                    csrf_key_id=csrf_key_id,
                    expires_at=now + timedelta(seconds=SESSION_SECONDS),
                    last_seen_at=now,
                    reauthenticated_at=now,
                )
            )
            outcome = (token, csrf_token, Principal(user.id, user.role, "session"))
    if outcome is None:
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid credentials")
    return outcome


def login(
    sf, email: str, password: str, csrf_secret: str, csrf_key_id: str = "k1"
) -> tuple[str, str, Principal]:
    return authenticate(sf, email, password, csrf_secret, csrf_key_id)


def get_principal(sf, raw_token: str | None) -> Principal | None:
    if not raw_token:
        return None
    now = now_utc()
    with sf.begin() as db:
        entry = db.get(BrowserSession, _digest(raw_token))
        if entry is None or entry.revoked_at is not None or _aware(entry.expires_at) <= now:
            return None
        # R2-08: Enforce 30-minute idle session timeout
        if entry.last_seen_at is not None:
            idle_seconds = (_aware(now) - _aware(entry.last_seen_at)).total_seconds()
            if idle_seconds > 1800:
                entry.revoked_at = now
                return None
        # Update last_seen_at throttled
        if (
            entry.last_seen_at is None
            or (_aware(now) - _aware(entry.last_seen_at)).total_seconds() > 60
        ):
            entry.last_seen_at = now
        user = db.get(User, entry.user_id)
        if user is None or not user.enabled:
            return None
        return Principal(user.id, user.role, "session")


def get_or_recover_csrf(sf, raw_token: str | None, csrf_keys: dict[str, str]) -> str:
    """DEC-08: GET /auth/context re-derives stable CSRF without mutating database."""
    if not raw_token:
        raise APIProblem(401, "UNAUTHENTICATED", "Login required")
    now = now_utc()
    with sf.begin() as db:
        entry = db.get(BrowserSession, _digest(raw_token))
        if entry is None or entry.revoked_at is not None or _aware(entry.expires_at) <= now:
            raise APIProblem(401, "UNAUTHENTICATED", "Login required")
        user = db.get(User, entry.user_id)
        if user is None or not user.enabled:
            raise APIProblem(401, "UNAUTHENTICATED", "User disabled")
        secret = csrf_keys.get(entry.csrf_key_id)
        if not secret:
            raise APIProblem(401, "SESSION_KEY_RETIRED", "Sign in again after key rotation")
    return derive_csrf(raw_token, secret, entry.csrf_key_id)


def issue_csrf(sf, raw_token: str, csrf_keys: dict[str, str]) -> str:
    return get_or_recover_csrf(sf, raw_token, csrf_keys)


def verify_csrf(sf, raw_token: str | None, submitted: str | None) -> bool:
    if not raw_token or not submitted:
        return False
    now = now_utc()
    with sf() as db:
        entry = db.get(BrowserSession, _digest(raw_token))
        return bool(
            entry
            and entry.revoked_at is None
            and _aware(entry.expires_at) > now
            and secrets.compare_digest(_digest(submitted), entry.csrf_digest)
        )


def reauthenticate_session(sf, raw_token: str | None, user_id: str, password: str) -> datetime:
    if not raw_token:
        raise APIProblem(401, "UNAUTHENTICATED", "Login required")
    with sf.begin() as db:
        user = db.get(User, user_id)
        if user is None or not user.enabled:
            raise APIProblem(401, "UNAUTHENTICATED", "Account invalid")
        try:
            PASSWORDS.verify(user.password_hash, password)
        except (VerifyMismatchError, InvalidHashError):
            raise APIProblem(401, "UNAUTHENTICATED", "Invalid password") from None

        entry = db.get(BrowserSession, _digest(raw_token))
        if entry is None or entry.revoked_at is not None or _aware(entry.expires_at) <= now_utc():
            raise APIProblem(401, "UNAUTHENTICATED", "Session expired")
        now = now_utc()
        entry.reauthenticated_at = now
        return now + timedelta(seconds=REAUTH_WINDOW_SECONDS)


def is_session_reauthenticated(sf, raw_token: str | None) -> bool:
    if not raw_token:
        return False
    now = now_utc()
    with sf() as db:
        entry = db.get(BrowserSession, _digest(raw_token))
        if entry is None or entry.revoked_at is not None or _aware(entry.expires_at) <= now:
            return False
        if entry.reauthenticated_at is None:
            return False
        return (
            _aware(now) - _aware(entry.reauthenticated_at)
        ).total_seconds() <= REAUTH_WINDOW_SECONDS


def revoke_session(sf, raw_token: str | None) -> None:
    if raw_token:
        with sf.begin() as db:
            entry = db.get(BrowserSession, _digest(raw_token))
            if entry:
                entry.revoked_at = now_utc()


def change_own_password(
    sf,
    raw_token: str | None,
    user_id: str,
    current_password: str,
    new_password: str,
    *,
    trace_id: str | None = None,
) -> dict:
    """Update password for an authenticated user without trimming spaces, revoking other sessions."""
    if "\x00" in new_password or not 12 <= len(new_password) <= 128:
        raise APIProblem(422, "INVALID_INPUT", "Password must contain 12 to 128 characters")
    if new_password == current_password:
        raise APIProblem(422, "INVALID_INPUT", "New password must differ from current password")
    now = now_utc()
    current_digest = _digest(raw_token) if raw_token else None
    with sf.begin() as db:
        user = db.scalar(select(User).where(User.id == user_id).with_for_update())
        if user is None or not user.enabled:
            raise APIProblem(401, "UNAUTHENTICATED", "Account invalid")
        try:
            PASSWORDS.verify(user.password_hash, current_password)
        except (VerifyMismatchError, InvalidHashError):
            raise APIProblem(401, "UNAUTHENTICATED", "Current password is incorrect") from None
        user.password_hash = PASSWORDS.hash(new_password)
        user.failed_attempts = 0
        user.locked_until = None
        user.version = getattr(user, "version", 0) + 1
        revoke_stmt = (
            update(BrowserSession)
            .where(
                BrowserSession.user_id == user.id,
                BrowserSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        if current_digest:
            revoke_stmt = revoke_stmt.where(BrowserSession.id != current_digest)
        revoked_count = db.execute(revoke_stmt).rowcount or 0
        db.add(
            AuditEvent(
                request_id=None,
                event_type="USER_PASSWORD_CHANGED",
                actor_type="user",
                actor_id=user.id,
                trace_id=trace_id,
                new_status="PASSWORD_CHANGED",
            )
        )
        return {
            "status": "ok",
            "revoked_other_sessions": int(revoked_count),
            "trace_id": trace_id,
        }


def list_users(sf) -> dict:
    with sf() as db:
        users = db.scalars(select(User).order_by(User.email).limit(100)).all()
        return {
            "items": [
                {
                    "id": user.id,
                    "email": user.email,
                    "role": user.role,
                    "enabled": user.enabled,
                    "version": getattr(user, "version", 0),
                }
                for user in users
            ]
        }


def _protect_last_admin(db, user_id: str):
    admin_lock(db)
    target = db.get(User, user_id)
    if target and target.role == "admin" and target.enabled:
        query = select(User).where(User.role == "admin", User.enabled.is_(True))
        bind = db.get_bind()
        if bind and getattr(bind.dialect, "name", "") == "postgresql":
            query = query.with_for_update()
        active_admins = db.scalars(query).all()
        if len(active_admins) <= 1 and (len(active_admins) == 0 or active_admins[0].id == user_id):
            raise APIProblem(
                409,
                "LAST_ADMIN_PROTECTED",
                "Cannot disable or revoke the last active administrator",
            )


def disable_user(
    sf,
    user_id: str,
    actor_id: str,
    trace_id: str | None = None,
    expected_version: int | None = None,
) -> dict:
    if actor_id == user_id:
        raise APIProblem(409, "INVALID_STATE", "Cannot disable your own admin account")
    with sf.begin() as db:
        admin_lock(db)
        user = db.get(User, user_id)
        if user is None:
            raise APIProblem(404, "NOT_FOUND", "Account not found")
        if expected_version is not None and getattr(user, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "User changed, refresh and retry")
        _protect_last_admin(db, user_id)
        user.enabled = False
        user.version = getattr(user, "version", 0) + 1
        db.execute(
            update(BrowserSession)
            .where(BrowserSession.user_id == user_id)
            .values(revoked_at=now_utc())
        )
        db.add(
            AuditEvent(
                request_id=None,
                event_type="USER_DISABLED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="DISABLED",
            )
        )
        return {
            "id": user_id,
            "email": user.email,
            "role": user.role,
            "enabled": False,
            "version": user.version,
            "trace_id": trace_id,
        }


def enable_user(
    sf,
    user_id: str,
    actor_id: str,
    trace_id: str | None = None,
    expected_version: int | None = None,
) -> dict:
    with sf.begin() as db:
        admin_lock(db)
        user = db.get(User, user_id)
        if user is None:
            raise APIProblem(404, "NOT_FOUND", "Account not found")
        if expected_version is not None and getattr(user, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "User changed, refresh and retry")
        user.enabled = True
        user.failed_attempts = 0
        user.locked_until = None
        user.version = getattr(user, "version", 0) + 1
        db.add(
            AuditEvent(
                request_id=None,
                event_type="USER_ENABLED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="ENABLED",
            )
        )
        return {
            "id": user_id,
            "email": user.email,
            "role": user.role,
            "enabled": True,
            "version": user.version,
            "trace_id": trace_id,
        }


def revoke_user_sessions(
    sf,
    user_id: str,
    actor_id: str,
    trace_id: str | None = None,
    expected_version: int | None = None,
) -> dict:
    with sf.begin() as db:
        admin_lock(db)
        user = db.get(User, user_id)
        if user is None:
            raise APIProblem(404, "NOT_FOUND", "Account not found")
        if expected_version is not None and getattr(user, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "User changed, refresh and retry")
        user.version = getattr(user, "version", 0) + 1
        db.execute(
            update(BrowserSession)
            .where(BrowserSession.user_id == user_id)
            .values(revoked_at=now_utc())
        )
        db.add(
            AuditEvent(
                request_id=None,
                event_type="USER_SESSIONS_REVOKED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="REVOKED",
            )
        )
        return {
            "id": user_id,
            "email": user.email,
            "role": user.role,
            "enabled": user.enabled,
            "version": user.version,
            "trace_id": trace_id,
        }
