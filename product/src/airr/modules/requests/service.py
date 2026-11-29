"""Atomic source-bound intake, immutable payload hashes and dedupe tombstones."""

import hashlib
import hmac
import json
import re
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from ...core.problem import APIProblem
from ...core.transactions import database_now, locked
from ..audit.models import AuditEvent
from ..jobs.models import Job
from ..sources.models import Source
from ..webhooks.models import WebhookNonce
from .models import IdempotencyKey, Request
from .queries import get_overview, get_request, get_request_events, list_requests
from .recovery import retry_request
from .schemas import Intake

IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}\Z")
__all__ = [
    "create_request",
    "payload_digest",
    "identifier_digest",
    "retry_request",
    "get_overview",
    "get_request",
    "get_request_events",
    "list_requests",
]


def payload_digest(payload: Intake) -> str:
    return hashlib.sha256(
        json.dumps(
            payload.model_dump(), sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def identifier_digest(key, source, external):
    return hmac.new(key.encode(), (source + "." + external).encode(), hashlib.sha256).hexdigest()


def create_request(
    sf,
    payload: Intake,
    source_id="default",
    webhook_nonce_digest=None,
    trace_id=None,
    idempotency_key=None,
    dedupe_key=None,
):
    if not dedupe_key or len(dedupe_key) < 32:
        raise APIProblem(503, "DEDUPE_NOT_CONFIGURED", "Dedupe protection key is required")
    if idempotency_key is not None and not IDEMPOTENCY_KEY.fullmatch(idempotency_key):
        raise APIProblem(422, "INVALID_INPUT", "Invalid idempotency key format")
    digest = payload_digest(payload)
    external_digest = identifier_digest(dedupe_key, source_id, payload.external_id)
    key_digest = hashlib.sha256(idempotency_key.encode()).hexdigest() if idempotency_key else None
    try:
        with sf.begin() as db:
            now = database_now(db)
            if source_id == "default":
                insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
                db.execute(
                    insert(Source)
                    .values(
                        id="default",
                        name="Default Source",
                        key_digest="0" * 64,
                        enabled=True,
                        version=0,
                        created_at=now,
                        updated_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=[Source.id])
                )
            source = locked(db, Source, source_id)
            if source is None or not source.enabled:
                raise APIProblem(403, "SOURCE_DISABLED", "Source is unavailable")
            if webhook_nonce_digest:
                db.execute(
                    delete(WebhookNonce).where(WebhookNonce.seen_at < now - timedelta(minutes=15))
                )
                if db.get(WebhookNonce, (source_id, webhook_nonce_digest)):
                    raise APIProblem(409, "WEBHOOK_REPLAY", "Webhook nonce was already used")
                db.add(
                    WebhookNonce(
                        source_id=source_id,
                        nonce_digest=webhook_nonce_digest,
                        seen_at=now,
                        expires_at=now + timedelta(minutes=15),
                    )
                )
            existing_key = db.get(IdempotencyKey, (source_id, key_digest)) if key_digest else None
            if existing_key and existing_key.expires_at:
                from ...core.transactions import aware

                if aware(existing_key.expires_at) <= now:
                    db.delete(existing_key)
                    db.flush()
                    existing_key = None
            record = (
                db.get(Request, existing_key.request_id)
                if existing_key
                else db.scalar(
                    select(Request).where(
                        Request.source_id == source_id,
                        (Request.external_id_digest == external_digest)
                        | (Request.external_id == payload.external_id),
                    )
                )
            )
            duplicate = record is not None
            if record:
                if record.redacted_at:
                    raise APIProblem(
                        409, "RETAINED_ID", "Identifier belongs to a retained terminal request"
                    )
                matches = record.payload_hash == digest
                if record.hash_version == 0:
                    matches = (
                        payload_digest(
                            Intake(
                                external_id=record.external_id,
                                subject=record.subject,
                                message=record.message,
                            )
                        )
                        == digest
                    )
                if not matches or (existing_key and existing_key.payload_hash != digest):
                    raise APIProblem(
                        409,
                        "IDEMPOTENCY_CONFLICT",
                        "Identifier is already bound to different content",
                    )
            else:
                pending = db.scalar(
                    select(func.count(Job.id))
                    .join(Request, Request.id == Job.request_id)
                    .where(Request.source_id == source_id, Job.status.in_(["PENDING", "CLAIMED"]))
                )
                if pending >= 1000:
                    raise APIProblem(
                        429, "SOURCE_BACKLOG_FULL", "Source queue is full", {"Retry-After": "30"}
                    )
                record = Request(
                    source_id=source_id,
                    external_id=payload.external_id,
                    external_id_digest=external_digest,
                    hash_version=1,
                    payload_hash=digest,
                    subject=payload.subject,
                    message=payload.message,
                    status="RECEIVED",
                )
                db.add(record)
                db.flush()
                db.add(Job(request_id=record.id, kind="classify", status="PENDING"))
                db.add(
                    AuditEvent(
                        request_id=record.id,
                        event_type="RECEIVED",
                        actor_type="source",
                        trace_id=trace_id,
                        new_status="RECEIVED",
                    )
                )
            if key_digest and existing_key is None:
                db.add(
                    IdempotencyKey(
                        source_id=source_id,
                        key_digest=key_digest,
                        request_id=record.id,
                        payload_hash=digest,
                        expires_at=now + timedelta(hours=24),
                    )
                )
            return {
                "request_id": record.id,
                "status": record.status,
                "duplicate": duplicate,
                "trace_id": trace_id,
            }
    except SQLAlchemyError:
        raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Intake storage is unavailable") from None
