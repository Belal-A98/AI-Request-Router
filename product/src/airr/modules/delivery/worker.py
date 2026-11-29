"""Commit send intent before HTTP and fence every completion with a live lease."""

import hashlib
import random
from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import select

from ...core.problem import APIProblem
from ...core.transactions import aware, database_now, locked
from ..audit.models import AuditEvent
from ..destinations.models import Destination
from ..destinations.sender import DeliveryRejected, send_signed_webhook
from ..destinations.service import (
    resolve_destination_signing_secret,
)
from ..jobs.claims import claim_next
from ..requests.models import Request
from ..sources.models import Source
from .models import Delivery, DeliveryAttempt
from .payload import verified_payload
from .safety import retry_is_safe


def process_delivery_once(sf, sender=None, settings=None):
    external = sender is not None or bool(settings and settings.enable_external_delivery)
    with sf.begin() as db:
        claim = claim_next(db, Delivery, external_enabled=external)
    if claim is None:
        return False
    did, rid, token = claim
    # Never hold this transaction across network I/O.
    with sf.begin() as db:
        req = locked(db, Request, rid)
        delivery = locked(db, Delivery, did)
        now = database_now(db)
        if (
            delivery.lease_token != token
            or not delivery.lease_expires_at
            or aware(delivery.lease_expires_at) <= now
        ):
            return False
        if req.status != "APPROVED":
            delivery.status = "UNKNOWN" if delivery.destination == "webhook" else "FAILED"
            delivery.blocked_reason = "REQUEST_STATE_CHANGED"
            delivery.lease_token = delivery.lease_expires_at = None
            return False
        source = db.get(Source, req.source_id)
        destination = (
            db.get(Destination, delivery.destination_id) if delivery.destination_id else None
        )
        if delivery.destination == "webhook" and (
            delivery.attempts_total >= 10
            or delivery.cycle_attempts >= 3
            or (delivery.cycle_attempts > 0 and not retry_is_safe(destination, delivery, now))
        ):
            delivery.status = "UNKNOWN"
            delivery.blocked_reason = "RETRY_SAFETY_EXPIRED"
            delivery.lease_token = delivery.lease_expires_at = None
            delivery.version += 1
            req.status = "DELIVERY_UNKNOWN"
            req.failure_stage = "delivery"
            req.version += 1
            db.add(
                AuditEvent(
                    request_id=rid,
                    event_type="DELIVERY_RETRY_BLOCKED",
                    actor_type="worker",
                    previous_status="APPROVED",
                    new_status=req.status,
                )
            )
            return False
        blocked = None
        if not source or not source.enabled:
            blocked = "SOURCE_DISABLED"
        elif delivery.destination == "webhook":
            if not destination or not destination.enabled:
                blocked = "DESTINATION_DISABLED"
            elif destination.revision != delivery.destination_revision:
                blocked = "DESTINATION_CHANGED"
            elif not external:
                blocked = "EXTERNAL_DISABLED"
            else:
                dest_host = (urlsplit(destination.url).hostname or "").lower()
                host_allowed = bool(getattr(destination, "host_approved", False)) or (
                    settings is not None and dest_host in settings.allowed_destination_hosts
                )
                if sender is None and not host_allowed:
                    blocked = "DESTINATION_HOST_NOT_APPROVED"
        try:
            raw = verified_payload(delivery)
        except APIProblem:
            blocked = "INVALID_SNAPSHOT"
        if blocked == "DESTINATION_CHANGED":
            # Older deployments may already contain stale approvals. Make them
            # visible to formal reconciliation instead of polling forever.
            uncertain = delivery.attempts_total > 0
            delivery.status = "UNKNOWN" if uncertain else "FAILED"
            delivery.blocked_reason = blocked
            delivery.lease_token = delivery.lease_expires_at = None
            delivery.version += 1
            req.status = "DELIVERY_UNKNOWN" if uncertain else "NEEDS_ATTENTION"
            req.failure_stage = "delivery"
            req.version += 1
            db.add(
                AuditEvent(
                    request_id=rid,
                    event_type="DELIVERY_CONFIGURATION_BLOCKED",
                    actor_type="worker",
                    previous_status="APPROVED",
                    new_status=req.status,
                )
            )
            return False
        if blocked:
            delivery.status = "PENDING"
            delivery.blocked_reason = blocked
            delivery.lease_token = delivery.lease_expires_at = None
            delivery.next_attempt_at = now + timedelta(seconds=30)
            return False
        secret = resolve_destination_signing_secret(destination, settings) if destination else None
        connector_type = (
            getattr(destination, "connector_type", "webhook") or "webhook"
            if destination
            else "webhook"
        )
        if destination and sender is None and connector_type == "webhook" and not secret:
            delivery.status = "PENDING"
            delivery.blocked_reason = "SIGNING_KEY_MISSING"
            delivery.lease_token = delivery.lease_expires_at = None
            delivery.next_attempt_at = now + timedelta(seconds=30)
            return False
        delivery.blocked_reason = None
        delivery.attempts_total += 1
        delivery.cycle_attempts += 1
        delivery.attempts = delivery.attempts_total
        delivery.first_send_at = delivery.first_send_at or now
        if destination and destination.dedupe_retention_seconds:
            delivery.dedupe_until = aware(delivery.first_send_at) + timedelta(
                seconds=destination.dedupe_retention_seconds
            )
        delivery.version += 1
        delivery_version, request_version = delivery.version, req.version
        attempt_no = delivery.attempts_total
        db.add(
            DeliveryAttempt(
                delivery_id=did,
                attempt_no=attempt_no,
                lease_token_digest=hashlib.sha256(token.encode()).hexdigest(),
                started_at=now,
            )
        )
        internal = delivery.destination == "internal"
    status_code, error, pre_send = None, None, False
    try:
        if internal:
            status_code = 200
        elif sender is not None:
            status_code = int(sender(destination, did, raw, secret))
        else:
            status_code = int(send_signed_webhook(destination, did, raw, secret))
    except DeliveryRejected:
        error, pre_send = "PRE_SEND_REJECTED", True
    except Exception:
        error = "SEND_UNKNOWN"
    with sf.begin() as db:
        req = locked(db, Request, rid)
        delivery = locked(db, Delivery, did)
        now = database_now(db)
        if (
            delivery.status != "CLAIMED"
            or delivery.lease_token != token
            or not delivery.lease_expires_at
            or aware(delivery.lease_expires_at) <= now
            or delivery.version != delivery_version
            or req.version != request_version
        ):
            return False
        destination = (
            db.get(Destination, delivery.destination_id) if delivery.destination_id else None
        )
        retry_at = None
        if internal or (status_code is not None and 200 <= status_code < 300):
            state, req_state = "SENT", "COMPLETED"
        elif pre_send:
            state, req_state = "FAILED", "NEEDS_ATTENTION"
        elif (
            status_code is not None
            and (status_code == 429 or 500 <= status_code < 600)
            and retry_is_safe(destination, delivery, now)
        ):
            delay = min(300, 5 * 2 ** (delivery.cycle_attempts - 1)) + random.uniform(0, 1)
            due = now + timedelta(seconds=delay)
            if (delivery.dedupe_until and due >= aware(delivery.dedupe_until)) or due >= aware(
                destination.proof_expires_at
            ):
                state, req_state = "UNKNOWN", "DELIVERY_UNKNOWN"
            else:
                state, req_state, retry_at = "RETRY_WAITING", "APPROVED", due
        else:
            state, req_state = "UNKNOWN", "DELIVERY_UNKNOWN"
        delivery.status, delivery.next_attempt_at = state, retry_at
        delivery.lease_token = delivery.lease_expires_at = None
        delivery.last_status_code, delivery.last_error_code = (
            status_code,
            error or ("RECEIVER_PROOF_REQUIRED" if state == "UNKNOWN" else None),
        )
        delivery.sent_at = now if state == "SENT" else None
        delivery.version += 1
        req.status = req_state
        req.failure_stage = "delivery" if state in {"FAILED", "UNKNOWN"} else None
        req.version += 1
        attempt = db.scalar(
            select(DeliveryAttempt).where(
                DeliveryAttempt.delivery_id == did, DeliveryAttempt.attempt_no == attempt_no
            )
        )
        attempt.finished_at, attempt.outcome, attempt.status_code, attempt.error_code = (
            now,
            state,
            status_code,
            delivery.last_error_code,
        )
        db.add(
            AuditEvent(
                request_id=rid,
                event_type="INTERNAL_RECORDED" if internal else "DELIVERY_" + state,
                actor_type="worker",
                previous_status="APPROVED",
                new_status=req_state,
            )
        )
    return True
