"""Source-scoped HMAC webhook intake with durable nonce replay rejection."""

import hashlib
import hmac
import re
import time
from typing import Annotated

from fastapi import APIRouter, Header, Request
from sqlalchemy.exc import SQLAlchemyError

from ...core.json_body import decode_object
from ...core.limits import consume_limit
from ...core.observability import BODY_LIMIT_BYTES
from ...core.problem import APIProblem
from ...core.secrets import decrypt_secret
from ..requests.schemas import Intake
from ..requests.service import create_request
from ..sources.connectors import extract_mapped_intake
from ..sources.models import Source

router = APIRouter()
_NONCE = re.compile(r"[A-Za-z0-9_-]{16,128}\Z")
_SOURCE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,49}\Z")


async def _verify_and_accept(
    request: Request,
    source_id: str,
    timestamp_header: str | None,
    nonce: str | None,
    signature: str | None,
):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > BODY_LIMIT_BYTES:
            raise APIProblem(413, "BODY_TOO_LARGE", "Maximum body size exceeded")
        raw.extend(chunk)

    if not _SOURCE_ID.fullmatch(source_id):
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication")
    if not nonce or not _NONCE.fullmatch(nonce):
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication")
    try:
        timestamp = int(timestamp_header or "")
    except (ValueError, TypeError):
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication") from None
    if abs(time.time() - timestamp) > 300:
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication")

    settings = request.app.state.settings
    source_exists = False
    source_enabled = False
    source_connector_type = "api_webhook"
    source_field_mapping: dict = {}
    db_secret = None
    try:
        with request.app.state.sf() as session:
            source = session.get(Source, source_id)
            if source is not None:
                source_exists = True
                source_enabled = bool(source.enabled)
                source_connector_type = (
                    getattr(source, "connector_type", "api_webhook") or "api_webhook"
                )
                source_field_mapping = dict(getattr(source, "field_mapping", None) or {})
                encrypted = getattr(source, "webhook_secret_encrypted", None)
                if encrypted and settings.protection_key:
                    try:
                        db_secret = decrypt_secret(
                            encrypted,
                            settings.protection_key,
                            context=f"source_webhook:{source_id}",
                        )
                    except ValueError:
                        db_secret = None
    except SQLAlchemyError:
        raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Database not ready") from None

    secret = (
        (db_secret or settings.webhook_secret)
        if source_id == "default"
        else (db_secret or settings.webhook_source_keys.get(source_id))
    )
    if source_id == "default" and not secret:
        raise APIProblem(503, "DEPENDENCY_UNAVAILABLE", "Webhook signing not configured")
    if not secret:
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication")

    if not signature or not re.fullmatch(r"sha256=[0-9a-f]{64}", signature):
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication")
    signed_bytes = str(timestamp).encode("ascii") + b"." + nonce.encode("ascii") + b"." + bytes(raw)
    expected = hmac.new(secret.encode("utf-8"), signed_bytes, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature[7:], expected):
        raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication")

    if source_id != "default" or source_exists:
        if not source_exists:
            raise APIProblem(401, "UNAUTHENTICATED", "Invalid webhook authentication")
        if not source_enabled:
            raise APIProblem(403, "SOURCE_DISABLED", "Source is disabled")

    consume_limit(request.app.state.sf, settings.protection_key, "source", source_id, 60, 60)
    try:
        decoded = decode_object(bytes(raw))
        payload = (
            extract_mapped_intake(decoded, source_field_mapping)
            if source_connector_type == "mapped_webhook"
            else Intake.model_validate(decoded)
        )
    except ValueError:
        raise APIProblem(422, "INVALID_INPUT", "Invalid request fields") from None

    return create_request(
        request.app.state.sf,
        payload,
        source_id=source_id,
        webhook_nonce_digest=hashlib.sha256(nonce.encode("ascii")).hexdigest(),
        trace_id=request.state.trace_id,
        dedupe_key=settings.dedupe_key,
        idempotency_key=request.headers.get("Idempotency-Key"),
    )


@router.post("/api/v1/webhooks/intake", status_code=202)
async def signed_webhook(
    request: Request,
    x_timestamp: Annotated[str | None, Header()] = None,
    x_nonce: Annotated[str | None, Header()] = None,
    x_signature: Annotated[str | None, Header()] = None,
):
    return await _verify_and_accept(request, "default", x_timestamp, x_nonce, x_signature)


@router.post("/api/v1/webhooks/{source_id}", status_code=202)
async def source_webhook(
    source_id: str,
    request: Request,
    x_timestamp: Annotated[str | None, Header()] = None,
    x_nonce: Annotated[str | None, Header()] = None,
    x_signature: Annotated[str | None, Header()] = None,
):
    return await _verify_and_accept(request, source_id, x_timestamp, x_nonce, x_signature)
