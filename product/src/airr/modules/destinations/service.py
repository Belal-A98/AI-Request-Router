"""Destination validation and administrative change transactions."""

import hashlib
import re
from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...core.identifiers import new_id, now_utc
from ...core.problem import APIProblem
from ...core.secrets import decrypt_secret, encrypt_secret
from ...core.transactions import locked
from ..audit.models import AuditEvent
from ..delivery.models import Delivery
from .configuration import prepare_connector as _prepare_connector
from .models import Destination
from .sender import ping_webhook


def evaluate_destination_readiness(dest: Destination, settings=None) -> tuple[bool, list[str]]:
    reasons = []
    if not dest.enabled:
        reasons.append("DESTINATION_DISABLED")
    if settings is not None and not settings.enable_external_delivery:
        reasons.append("EXTERNAL_DELIVERY_DISABLED")
    if (getattr(dest, "connector_type", "webhook") or "webhook") != "webhook":
        reasons.append("UNSUPPORTED_CONNECTOR")
    host = (urlsplit(dest.url or "").hostname or "").lower()
    approved = bool(dest.host_approved) or (
        settings is not None and host in settings.allowed_destination_hosts
    )
    if not approved:
        reasons.append("DESTINATION_HOST_NOT_APPROVED")
    signing = (
        bool(dest.signing_secret_encrypted)
        if settings is None
        else bool(resolve_destination_signing_secret(dest, settings))
    )
    if not signing:
        reasons.append("SIGNING_KEY_MISSING")
    return not reasons, reasons


def _dest_dict(r: Destination, trace_id: str | None = None, settings=None) -> dict:
    display_url = r.url
    ctype = getattr(r, "connector_type", "webhook") or "webhook"
    cfg = dict(getattr(r, "connector_config", None) or {})
    ready, blocking_reasons = evaluate_destination_readiness(r, settings)
    return {
        "id": r.id,
        "name": r.name,
        "https_url": display_url,
        "url": display_url,
        "enabled": r.enabled,
        "version": getattr(r, "version", 0),
        "revision": getattr(r, "revision", 1),
        "signing_key_id": getattr(r, "secret_ref", None),
        "signing_configured": bool(getattr(r, "signing_secret_encrypted", None)),
        "host_approved": bool(getattr(r, "host_approved", False)),
        "connector_type": ctype,
        "connector_config": cfg,
        "payload_policy": getattr(r, "payload_policy", "metadata_only"),
        "shared_fields": getattr(r, "shared_fields", {}),
        "receiver_idempotency_capability": getattr(r, "receiver_idempotency_capability", "UNKNOWN"),
        "dedupe_retention_seconds": getattr(r, "dedupe_retention_seconds", None),
        "proof_expires_at": r.proof_expires_at.isoformat()
        if getattr(r, "proof_expires_at", None)
        else None,
        "ready": ready,
        "blocking_reasons": blocking_reasons,
        "trace_id": trace_id,
    }


def _require_no_active_deliveries(db, destination_id):
    if db.scalar(
        select(Delivery.id)
        .where(
            Delivery.destination_id == destination_id,
            Delivery.status.in_(["PENDING", "CLAIMED", "RETRY_WAITING", "UNKNOWN", "FAILED"]),
        )
        .limit(1)
    ):
        raise APIProblem(
            409,
            "DESTINATION_IN_USE",
            "Resolve outstanding deliveries before changing destination security or connector settings",
        )


def _clean_secret_ref(secret_ref: str | None) -> str | None:
    if secret_ref is None:
        return None
    cleaned = secret_ref.strip()
    if not cleaned:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cleaned):
        raise APIProblem(422, "INVALID_INPUT", "Invalid destination secret reference")
    return cleaned


def _validate_signing_secret(secret: str | None) -> str | None:
    if secret is None:
        return None
    cleaned = secret.strip()
    if not cleaned:
        return None
    if len(cleaned) < 32 or cleaned.startswith("REPLACE_"):
        raise APIProblem(422, "INVALID_INPUT", "Signing secret must be at least 32 characters")
    return cleaned


def resolve_destination_signing_secret(destination: Destination, settings) -> str | None:
    if destination is None:
        return None
    encrypted = getattr(destination, "signing_secret_encrypted", None)
    if encrypted and settings and settings.protection_key:
        try:
            return decrypt_secret(
                encrypted,
                settings.protection_key,
                context=f"destination_signing:{destination.id}",
            )
        except ValueError:
            pass
    if settings:
        return settings.destination_secrets.get(destination.secret_ref or destination.id)
    return None


def resolve_destination_connector_url(destination, settings):
    if destination.connector_type != "webhook":
        raise APIProblem(422, "INVALID_INPUT", "Unsupported destination connector")
    return destination.url


def create_destination(
    sf,
    name: str,
    url: str | None,
    actor_id: str,
    trace_id: str | None = None,
    secret_ref: str | None = None,
    payload_policy: str = "metadata_only",
    shared_fields: dict | None = None,
    sharing_basis: str | None = None,
    signing_secret: str | None = None,
    host_approved: bool = False,
    protection_key: str | None = None,
    connector_type: str = "webhook",
    connector_config: dict | None = None,
    connector_password: str | None = None,
) -> dict:
    shared_fields = shared_fields or {}
    if payload_policy not in {"metadata_only", "approved_details"} or not set(shared_fields) <= {
        "subject",
        "message",
    }:
        raise APIProblem(422, "INVALID_INPUT", "Unsupported payload policy or sharing fields")
    if payload_policy == "metadata_only" and any(shared_fields.values()):
        raise APIProblem(
            422, "INVALID_INPUT", "Metadata-only destinations cannot share request text"
        )
    if payload_policy == "approved_details" and (
        not any(shared_fields.values()) or not sharing_basis or len(sharing_basis.strip()) < 8
    ):
        raise APIProblem(
            422, "SHARING_NOT_APPROVED", "A sharing decision and field allowlist are required"
        )
    cleaned_ref = _clean_secret_ref(secret_ref)
    cleaned_secret = _validate_signing_secret(signing_secret)
    dest_id = new_id()
    kind, normalized_url, sanitized_cfg, encrypted_conn_pw = _prepare_connector(
        connector_type=connector_type,
        url=url,
        connector_config=connector_config,
        connector_password=connector_password,
        clear_connector_password=False,
        existing_encrypted=None,
        protection_key=protection_key,
        dest_id=dest_id,
    )
    encrypted_secret = (
        encrypt_secret(
            cleaned_secret,
            protection_key,
            context=f"destination_signing:{dest_id}",
        )
        if cleaned_secret and protection_key
        else None
    )
    if cleaned_secret and not encrypted_secret:
        raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Secret protection key is unavailable")
    normalized_name = name.strip()
    if not normalized_name or len(normalized_name) > 80:
        raise APIProblem(422, "INVALID_INPUT", "Invalid destination name")
    try:
        with sf.begin() as db:
            if db.scalar(select(Destination).where(Destination.name == normalized_name)):
                raise APIProblem(409, "ALREADY_EXISTS", "Destination name already exists")
            row = Destination(
                id=dest_id,
                name=normalized_name,
                url=normalized_url,
                enabled=False,
                secret_ref=cleaned_ref,
                signing_secret_encrypted=encrypted_secret,
                host_approved=bool(host_approved),
                connector_type=kind,
                connector_config=sanitized_cfg,
                connector_credentials_encrypted=encrypted_conn_pw,
                revision=1,
                version=0,
                payload_policy=payload_policy,
                shared_fields=shared_fields,
                receiver_idempotency_capability="UNKNOWN",
            )
            db.add(row)
            db.flush()
            db.add(
                AuditEvent(
                    request_id=None,
                    event_type="DESTINATION_CREATED",
                    actor_type="admin",
                    actor_id=actor_id,
                    trace_id=trace_id,
                    new_status="DISABLED",
                    reason_digest=hashlib.sha256(sharing_basis.encode()).hexdigest()
                    if sharing_basis
                    else None,
                )
            )
            return _dest_dict(row, trace_id)
    except IntegrityError:
        raise APIProblem(409, "ALREADY_EXISTS", "Destination name already exists") from None


def list_destinations(sf, settings=None) -> dict:
    with sf() as db:
        rows = db.scalars(select(Destination).order_by(Destination.name).limit(100)).all()
        return {"items": [_dest_dict(r, settings=settings) for r in rows]}


def set_destination_enabled(
    sf,
    destination_id: str,
    enabled: bool,
    actor_id: str,
    trace_id: str | None = None,
    expected_version: int | None = None,
) -> dict:
    with sf.begin() as db:
        row = locked(db, Destination, destination_id)
        if row is None:
            raise APIProblem(404, "NOT_FOUND", "Destination not found")
        old = "ENABLED" if row.enabled else "DISABLED"
        if expected_version is None or row.version != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh destination before changing it")
        row.enabled = enabled
        row.version = getattr(row, "version", 0) + 1
        db.add(
            AuditEvent(
                request_id=None,
                event_type="DESTINATION_STATUS_CHANGED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                previous_status=old,
                new_status="ENABLED" if enabled else "DISABLED",
            )
        )
        return _dest_dict(row, trace_id)


def record_receiver_proof(
    sf,
    destination_id: str,
    expected_version: int,
    supported: bool,
    proof_ref: str,
    dedupe_retention_seconds: int = 604800,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    with sf.begin() as db:
        dest = locked(db, Destination, destination_id)
        if dest is None:
            raise APIProblem(404, "NOT_FOUND", "Destination not found")
        if getattr(dest, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Destination changed, refresh and retry")
        now = now_utc()
        dest.receiver_idempotency_capability = "VERIFIED" if supported else "UNSUPPORTED"
        dest.dedupe_retention_seconds = dedupe_retention_seconds
        dest.proof_ref = proof_ref
        dest.proof_verified_at = now
        dest.proof_expires_at = now + timedelta(days=30)
        dest.version = getattr(dest, "version", 0) + 1
        db.add(
            AuditEvent(
                request_id=None,
                event_type="DESTINATION_RECEIVER_PROOF_RECORDED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                evidence_ref=proof_ref,
                new_status=dest.receiver_idempotency_capability,
            )
        )
        return _dest_dict(dest, trace_id)


def configure_destination_security(
    sf,
    protection_key: str,
    destination_id: str,
    *,
    expected_version: int,
    secret_ref: str | None = None,
    signing_secret: str | None = None,
    clear_signing_secret: bool = False,
    host_approved: bool,
    actor_id: str,
    trace_id: str | None = None,
) -> dict:
    cleaned_ref = _clean_secret_ref(secret_ref)
    cleaned_secret = None if clear_signing_secret else _validate_signing_secret(signing_secret)
    encrypted = (
        encrypt_secret(
            cleaned_secret,
            protection_key,
            context=f"destination_signing:{destination_id}",
        )
        if cleaned_secret
        else None
    )
    with sf.begin() as db:
        dest = locked(db, Destination, destination_id)
        if dest is None:
            raise APIProblem(404, "NOT_FOUND", "Destination not found")
        if getattr(dest, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Destination changed, refresh and retry")
        changed = (
            dest.secret_ref != cleaned_ref
            or bool(getattr(dest, "host_approved", False)) != bool(host_approved)
            or clear_signing_secret
            or encrypted is not None
        )
        dest.secret_ref = cleaned_ref
        dest.host_approved = bool(host_approved)
        if clear_signing_secret:
            dest.signing_secret_encrypted = None
        elif encrypted is not None:
            dest.signing_secret_encrypted = encrypted
        dest.version = getattr(dest, "version", 0) + 1
        if changed:
            _require_no_active_deliveries(db, destination_id)
            dest.revision = getattr(dest, "revision", 1) + 1
        dest.updated_at = now_utc()
        db.add(
            AuditEvent(
                request_id=None,
                event_type="DESTINATION_SECURITY_UPDATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status="HOST_APPROVED" if host_approved else "HOST_UNAPPROVED",
            )
        )
        return _dest_dict(dest, trace_id)


def update_destination_connector(
    sf,
    protection_key: str,
    destination_id: str,
    *,
    expected_version: int,
    connector_type: str,
    url: str | None = None,
    connector_config: dict | None = None,
    connector_password: str | None = None,
    clear_connector_password: bool = False,
    actor_id: str,
    trace_id: str | None = None,
) -> dict:
    with sf.begin() as db:
        dest = locked(db, Destination, destination_id)
        if dest is None:
            raise APIProblem(404, "NOT_FOUND", "Destination not found")
        if getattr(dest, "version", 0) != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Destination changed, refresh and retry")
        kind, normalized_url, sanitized_cfg, encrypted_pw = _prepare_connector(
            connector_type=connector_type,
            url=url if url is not None else dest.url,
            connector_config=connector_config,
            connector_password=connector_password,
            clear_connector_password=clear_connector_password,
            existing_encrypted=None,
            protection_key=protection_key,
            dest_id=dest.id,
        )
        changed = (
            (getattr(dest, "connector_type", "webhook") or "webhook") != kind
            or dest.url != normalized_url
            or dict(getattr(dest, "connector_config", None) or {}) != sanitized_cfg
            or encrypted_pw != getattr(dest, "connector_credentials_encrypted", None)
        )
        dest.connector_type = kind
        dest.url = normalized_url
        dest.connector_config = sanitized_cfg
        dest.connector_credentials_encrypted = encrypted_pw
        dest.version = getattr(dest, "version", 0) + 1
        if changed:
            _require_no_active_deliveries(db, destination_id)
            dest.revision = getattr(dest, "revision", 1) + 1
        dest.updated_at = now_utc()
        db.add(
            AuditEvent(
                request_id=None,
                event_type="DESTINATION_CONNECTOR_UPDATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status=kind.upper(),
            )
        )
        return _dest_dict(dest, trace_id)


def ping_destination(
    sf,
    settings,
    destination_id: str,
    *,
    actor_id: str,
    trace_id: str | None = None,
) -> dict:
    # Read destination configuration outside of any network call.
    with sf() as db:
        dest = db.get(Destination, destination_id)
        if dest is None:
            raise APIProblem(404, "NOT_FOUND", "Destination not found")
        snapshot = Destination(
            id=dest.id,
            name=dest.name,
            url=dest.url,
            enabled=dest.enabled,
            secret_ref=dest.secret_ref,
            signing_secret_encrypted=getattr(dest, "signing_secret_encrypted", None),
            host_approved=bool(getattr(dest, "host_approved", False)),
            connector_type=getattr(dest, "connector_type", "webhook") or "webhook",
            connector_config=dict(getattr(dest, "connector_config", None) or {}),
            connector_credentials_encrypted=getattr(dest, "connector_credentials_encrypted", None),
            revision=getattr(dest, "revision", 1),
            version=getattr(dest, "version", 0),
        )
    snapshot.url = resolve_destination_connector_url(snapshot, settings)
    secret = resolve_destination_signing_secret(snapshot, settings)
    probe_id = new_id()
    result = ping_webhook(snapshot, secret, probe_id=probe_id)
    result["trace_id"] = trace_id

    with sf.begin() as db:
        db.add(
            AuditEvent(
                request_id=None,
                event_type="DESTINATION_PING_TESTED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                evidence_ref=probe_id,
                new_status="OK" if result["ok"] else (result["error_code"] or "FAILED"),
            )
        )
    return result
