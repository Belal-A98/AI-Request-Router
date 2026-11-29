"""Manage high-entropy source credentials and admin operations."""

import hashlib
import re
import secrets

from sqlalchemy import select

from ...core.identifiers import now_utc
from ...core.problem import APIProblem
from ...core.secrets import encrypt_secret
from ..audit.models import AuditEvent
from .configuration import prepare_source_connector as _prepare_source_connector
from .models import Source

_SOURCE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,49}\Z")


def digest_api_key(api_key: str) -> str:
    """SHA-256 is suitable here only for randomly generated 256-bit credentials."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def _new_key() -> str:
    return "airr_src_" + secrets.token_urlsafe(32)


def provision_source(sf, source_id: str) -> str:
    """Convenience helper for programmatic provisioning in tests and CLI."""
    if not _SOURCE_ID.fullmatch(source_id) or source_id in {"default", "intake"}:
        raise ValueError("Invalid or reserved source identifier")
    key = _new_key()
    with sf.begin() as session:
        if session.get(Source, source_id) is not None:
            raise ValueError("Source already exists")
        session.add(
            Source(
                id=source_id,
                name=source_id,
                key_digest=digest_api_key(key),
                enabled=True,
                version=0,
            )
        )
    return key


def _source_view(s: Source, trace_id: str | None = None) -> dict:
    data = {
        "id": s.id,
        "name": getattr(s, "name", s.id) or s.id,
        "enabled": s.enabled,
        "version": getattr(s, "version", 0) or 0,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "webhook_secret_configured": bool(getattr(s, "webhook_secret_encrypted", None)),
        "webhook_key_id": getattr(s, "hmac_current_kid", None),
        "connector_type": getattr(s, "connector_type", "api_webhook") or "api_webhook",
        "field_mapping": dict(getattr(s, "field_mapping", None) or {}),
    }
    if trace_id is not None:
        data["trace_id"] = trace_id
    return data


def list_sources(sf) -> dict:
    with sf() as session:
        sources = session.scalars(select(Source).order_by(Source.id)).all()
        return {"items": [_source_view(s) for s in sources]}


def create_source(
    sf,
    source_id: str,
    name: str,
    actor_id: str | None = None,
    trace_id: str | None = None,
    *,
    connector_type: str = "api_webhook",
    field_mapping: dict | None = None,
    imap_config: dict | None = None,
    imap_password: str | None = None,
    protection_key: str | None = None,
) -> dict:
    if not _SOURCE_ID.fullmatch(source_id) or source_id in {"intake", "default"}:
        raise APIProblem(422, "INVALID_INPUT", "Invalid source identifier format")
    kind, cleaned_mapping, sanitized_imap, encrypted_pw = _prepare_source_connector(
        source_id=source_id,
        connector_type=connector_type,
        field_mapping=field_mapping,
        imap_config=imap_config,
        imap_password=imap_password,
        clear_imap_password=False,
        existing_encrypted=None,
        protection_key=protection_key,
    )
    key = _new_key()
    with sf.begin() as session:
        if session.get(Source, source_id) is not None:
            raise APIProblem(409, "ALREADY_EXISTS", f"Source {source_id} already exists")
        row = Source(
            id=source_id,
            name=name,
            key_digest=digest_api_key(key),
            enabled=True,
            connector_type=kind,
            field_mapping=cleaned_mapping,
            imap_config=sanitized_imap,
            imap_credentials_encrypted=encrypted_pw,
            version=0,
        )
        session.add(row)
        session.add(
            AuditEvent(
                request_id=None,
                event_type="SOURCE_CREATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="ENABLED",
            )
        )
        session.flush()
        out = _source_view(row, trace_id)
        out["api_key"] = key
        return out


def rotate_source_key(
    sf,
    source_id: str,
    expected_version: int | None = None,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict | str:
    key = _new_key()
    with sf.begin() as session:
        source = session.scalar(select(Source).where(Source.id == source_id).with_for_update())
        if source is None:
            if expected_version is None:
                raise ValueError("Source does not exist")
            raise APIProblem(404, "NOT_FOUND", "Source does not exist")
        if expected_version is not None and getattr(source, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Source changed, refresh and retry")
        source.key_digest = digest_api_key(key)
        source.version = getattr(source, "version", 0) + 1
        source.updated_at = now_utc()
        session.add(
            AuditEvent(
                request_id=None,
                event_type="SOURCE_KEY_ROTATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="ROTATED",
            )
        )
        session.flush()
        if expected_version is None:
            return key
        out = _source_view(source, trace_id)
        out["api_key"] = key
        return out


def set_source_enabled(
    sf,
    source_id: str,
    enabled: bool,
    expected_version: int | None = None,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict | None:
    with sf.begin() as session:
        source = session.scalar(select(Source).where(Source.id == source_id).with_for_update())
        if source is None:
            if expected_version is None:
                raise ValueError("Source does not exist")
            raise APIProblem(404, "NOT_FOUND", "Source does not exist")
        if expected_version is not None and getattr(source, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Source changed, refresh and retry")
        source.enabled = enabled
        source.version = getattr(source, "version", 0) + 1
        source.updated_at = now_utc()
        session.add(
            AuditEvent(
                request_id=None,
                event_type="SOURCE_ENABLED" if enabled else "SOURCE_DISABLED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="ENABLED" if enabled else "DISABLED",
            )
        )
        session.flush()
        if expected_version is None:
            return None
        return _source_view(source, trace_id)


def rotate_source_webhook_secret(
    sf,
    protection_key: str,
    source_id: str,
    expected_version: int,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    raw_secret = "airr_whsec_" + secrets.token_urlsafe(32)
    key_id = "whk_" + secrets.token_hex(6)
    ciphertext = encrypt_secret(
        raw_secret,
        protection_key,
        context=f"source_webhook:{source_id}",
    )
    with sf.begin() as session:
        source = session.scalar(select(Source).where(Source.id == source_id).with_for_update())
        if source is None:
            raise APIProblem(404, "NOT_FOUND", "Source does not exist")
        if getattr(source, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Source changed, refresh and retry")
        source.webhook_secret_encrypted = ciphertext
        source.hmac_current_kid = key_id
        source.hmac_secret_ref = "db:" + key_id
        source.version = getattr(source, "version", 0) + 1
        source.updated_at = now_utc()
        session.add(
            AuditEvent(
                request_id=None,
                event_type="SOURCE_WEBHOOK_SECRET_ROTATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                evidence_ref=key_id,
                new_status="CONFIGURED",
            )
        )
        session.flush()
        out = _source_view(source, trace_id)
        out["webhook_secret"] = raw_secret
        return out


def clear_source_webhook_secret(
    sf,
    source_id: str,
    expected_version: int,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    with sf.begin() as session:
        source = session.scalar(select(Source).where(Source.id == source_id).with_for_update())
        if source is None:
            raise APIProblem(404, "NOT_FOUND", "Source does not exist")
        if getattr(source, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Source changed, refresh and retry")
        source.webhook_secret_encrypted = None
        source.hmac_current_kid = None
        source.hmac_secret_ref = None
        source.version = getattr(source, "version", 0) + 1
        source.updated_at = now_utc()
        session.add(
            AuditEvent(
                request_id=None,
                event_type="SOURCE_WEBHOOK_SECRET_CLEARED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="CLEARED",
            )
        )
        session.flush()
        return _source_view(source, trace_id)


def update_source_connector(
    sf,
    protection_key: str,
    source_id: str,
    *,
    expected_version: int,
    connector_type: str,
    field_mapping: dict | None = None,
    imap_config: dict | None = None,
    imap_password: str | None = None,
    clear_imap_password: bool = False,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    with sf.begin() as session:
        source = session.scalar(select(Source).where(Source.id == source_id).with_for_update())
        if source is None:
            raise APIProblem(404, "NOT_FOUND", "Source does not exist")
        if getattr(source, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Source changed, refresh and retry")
        kind, cleaned_mapping, sanitized_imap, encrypted_pw = _prepare_source_connector(
            source_id=source_id,
            connector_type=connector_type,
            field_mapping=field_mapping,
            imap_config=imap_config,
            imap_password=imap_password,
            clear_imap_password=clear_imap_password,
            existing_encrypted=getattr(source, "imap_credentials_encrypted", None),
            protection_key=protection_key,
        )
        source.connector_type = kind
        source.field_mapping = cleaned_mapping
        source.imap_config = sanitized_imap
        source.imap_credentials_encrypted = encrypted_pw
        source.version = getattr(source, "version", 0) + 1
        source.updated_at = now_utc()
        session.add(
            AuditEvent(
                request_id=None,
                event_type="SOURCE_CONNECTOR_UPDATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status=kind.upper(),
            )
        )
        session.flush()
        return _source_view(source, trace_id)


def resolve_source_key(sf, api_key: str) -> Source | None:
    """Return a detached source record; caller enforces enabled state."""
    with sf() as session:
        source = session.scalar(select(Source).where(Source.key_digest == digest_api_key(api_key)))
        if source is None:
            return None
        return Source(id=source.id, key_digest=source.key_digest, enabled=source.enabled)
