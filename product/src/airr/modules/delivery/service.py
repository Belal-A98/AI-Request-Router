"""Versioned, evidence-based recovery; administrative actions never perform HTTP."""

import hashlib

from sqlalchemy import select, update

from ...core.problem import APIProblem
from ...core.transactions import aware, database_now, locked
from ..audit.models import AuditEvent
from ..requests.models import Request
from .models import Delivery, DeliveryAttempt
from .payload import verified_payload

DECISIONS = {"confirmed_delivered", "confirmed_not_delivered", "close_unresolved"}


def get_delivery_detail(sf, delivery_id: str, trace_id: str | None = None) -> dict:
    with sf() as db:
        delivery = db.get(Delivery, delivery_id)
        if delivery is None:
            raise APIProblem(404, "NOT_FOUND", "Delivery not found")
        req = db.get(Request, delivery.request_id)
        attempts = db.scalars(
            select(DeliveryAttempt)
            .where(DeliveryAttempt.delivery_id == delivery_id)
            .order_by(DeliveryAttempt.attempt_no)
        ).all()
        return {
            "id": delivery.id,
            "request_id": delivery.request_id,
            "request_version": req.version,
            "destination_id": delivery.destination_id,
            "kind": delivery.kind,
            "status": delivery.status,
            "version": delivery.version,
            "attempts_total": delivery.attempts_total,
            "cycle_attempts": delivery.cycle_attempts,
            "payload_sha256": delivery.payload_sha256,
            "payload_policy": delivery.payload_policy,
            "shared_fields": delivery.shared_fields,
            "blocked_reason": delivery.blocked_reason,
            "attempts": [
                {
                    "attempt_no": a.attempt_no,
                    "outcome": a.outcome,
                    "status_code": a.status_code,
                    "error_code": a.error_code,
                    "started_at": a.started_at.isoformat(),
                    "finished_at": a.finished_at.isoformat() if a.finished_at else None,
                }
                for a in attempts
            ],
            "trace_id": trace_id,
        }


def reconcile_delivery(
    sf,
    delivery_id: str,
    decision: str,
    reason: str,
    actor_id: str,
    trace_id: str | None = None,
    expected_request_version: int | None = None,
    expected_delivery_version: int | None = None,
    evidence_ref: str | None = None,
    quiescence_receipt: str | None = None,
) -> dict:
    if decision not in DECISIONS or not 8 <= len(reason.strip()) <= 500:
        raise APIProblem(422, "INVALID_INPUT", "A valid decision and reason are required")
    if not actor_id or expected_request_version is None or expected_delivery_version is None:
        raise APIProblem(422, "EVIDENCE_REQUIRED", "Named actor and both versions are required")
    if not evidence_ref or not 1 <= len(evidence_ref.strip()) <= 200:
        raise APIProblem(422, "EVIDENCE_REQUIRED", "Independent receiver evidence is required")
    if decision == "confirmed_not_delivered" and (
        not quiescence_receipt or not quiescence_receipt.strip()
    ):
        raise APIProblem(
            422, "QUIESCENCE_REQUIRED", "Receipt confirming all old senders stopped is required"
        )
    with sf.begin() as db:
        reference = db.get(Delivery, delivery_id)
        if reference is None:
            raise APIProblem(404, "NOT_FOUND", "Delivery not found")
        req = locked(db, Request, reference.request_id)
        delivery = locked(db, Delivery, delivery_id)
        now = database_now(db)
        if delivery.destination != "webhook":
            raise APIProblem(
                409, "INVALID_STATE", "Internal deliveries cannot be reconciled externally"
            )
        if delivery.status == "CLAIMED":
            if not delivery.lease_expires_at or aware(delivery.lease_expires_at) > now:
                raise APIProblem(409, "CONCURRENT_LEASE", "Delivery still has an active owner")
        elif delivery.status not in {"UNKNOWN", "FAILED"}:
            raise APIProblem(409, "INVALID_STATE", "Delivery does not require reconciliation")
        if req.version != expected_request_version or delivery.version != expected_delivery_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh both records before reconciling")
        prior = req.status
        if decision == "confirmed_not_delivered":
            verified_payload(delivery)
            if delivery.attempts_total >= 10:
                raise APIProblem(409, "ATTEMPT_LIMIT", "Lifetime delivery attempt limit reached")
            delivery_status, request_status = "PENDING", "APPROVED"
            changes = {"cycle_attempts": 0, "retry_cycle": delivery.retry_cycle + 1}
        elif decision == "confirmed_delivered":
            delivery_status, request_status = "SENT", "COMPLETED"
            changes = {"sent_at": now}
        else:
            delivery_status, request_status = "CLOSED_UNRESOLVED", "CLOSED_UNRESOLVED"
            changes = {}
        d_changed = db.execute(
            update(Delivery)
            .where(
                Delivery.id == delivery.id,
                Delivery.version == expected_delivery_version,
            )
            .values(
                status=delivery_status,
                version=Delivery.version + 1,
                lease_token=None,
                lease_expires_at=None,
                next_attempt_at=None,
                blocked_reason=None,
                **changes,
            )
        ).rowcount
        r_changed = db.execute(
            update(Request)
            .where(
                Request.id == req.id,
                Request.version == expected_request_version,
            )
            .values(status=request_status, version=Request.version + 1)
        ).rowcount
        if d_changed != 1 or r_changed != 1:
            raise APIProblem(409, "VERSION_CONFLICT", "Records changed during reconciliation")
        db.add(
            AuditEvent(
                request_id=req.id,
                event_type="DELIVERY_RECONCILED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                previous_status=prior,
                new_status=request_status,
                reason_digest=hashlib.sha256(reason.strip().encode()).hexdigest(),
                evidence_ref=evidence_ref.strip(),
                quiescence_receipt=quiescence_receipt,
            )
        )
        return {
            "delivery_id": delivery.id,
            "status": delivery_status,
            "request_status": request_status,
            "delivery_version": expected_delivery_version + 1,
            "request_version": expected_request_version + 1,
            "trace_id": trace_id,
        }


def list_deliveries(sf, status: str | None = None, *, limit: int = 50, offset: int = 0) -> dict:
    if not 1 <= limit <= 100 or offset < 0:
        raise APIProblem(422, "INVALID_INPUT", "Invalid pagination")
    allowed = {
        "PENDING",
        "CLAIMED",
        "RETRY_WAITING",
        "SENT",
        "UNKNOWN",
        "FAILED",
        "CLOSED_UNRESOLVED",
    }
    if status is not None and status not in allowed:
        raise APIProblem(422, "INVALID_INPUT", "Unsupported delivery state")
    with sf() as db:
        query = select(Delivery)
        if status:
            query = query.where(Delivery.status == status)
        rows = db.scalars(
            query.order_by(Delivery.created_at.desc(), Delivery.id).limit(limit).offset(offset)
        ).all()
        return {
            "items": [
                {
                    "id": d.id,
                    "request_id": d.request_id,
                    "destination_id": d.destination_id,
                    "kind": d.kind,
                    "status": d.status,
                    "version": d.version,
                    "attempts": d.attempts_total,
                    "last_status_code": d.last_status_code,
                    "last_error_code": d.last_error_code,
                    "blocked_reason": d.blocked_reason,
                    "next_attempt_at": d.next_attempt_at.isoformat() if d.next_attempt_at else None,
                }
                for d in rows
            ]
        }


def cancel_delivery(
    sf,
    delivery_id: str,
    reason: str,
    actor_id: str,
    *,
    expected_request_version: int,
    expected_delivery_version: int,
    trace_id: str | None = None,
) -> dict:
    """Cancel a PENDING delivery with zero send attempts, returning Request to PENDING_REVIEW."""
    cleaned_reason = reason.strip()
    if not actor_id or not 8 <= len(cleaned_reason) <= 500:
        raise APIProblem(422, "INVALID_INPUT", "Named administrator and reason are required")
    with sf.begin() as db:
        current = db.get(Delivery, delivery_id)
        if current is None:
            raise APIProblem(404, "NOT_FOUND", "Delivery not found")
        req = locked(db, Request, current.request_id)
        delivery = locked(db, Delivery, delivery_id)
        if req is None or delivery is None:
            raise APIProblem(404, "NOT_FOUND", "Delivery not found")
        if req.version != expected_request_version or delivery.version != expected_delivery_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh delivery before cancelling")
        has_attempt = db.scalar(
            select(DeliveryAttempt.id).where(DeliveryAttempt.delivery_id == delivery.id).limit(1)
        )
        if (
            delivery.status != "PENDING"
            or delivery.attempts_total != 0
            or (delivery.attempts or 0) != 0
            or delivery.lease_token is not None
            or delivery.lease_expires_at is not None
            or has_attempt is not None
            or req.status != "APPROVED"
            or req.redacted_at is not None
        ):
            raise APIProblem(
                409,
                "INVALID_STATE",
                "Only unattempted pending deliveries without an active lease can be cancelled",
            )
        delivery.status = "CANCELLED"
        delivery.blocked_reason = "CANCELLED_BEFORE_SEND"
        delivery.next_attempt_at = None
        delivery.version += 1
        req.status = "PENDING_REVIEW"
        req.failure_stage = None
        req.approval_mode = "human"
        req.approval_policy_revision = None
        req.approved_by = None
        req.approved_at = None
        req.version += 1
        db.add(
            AuditEvent(
                request_id=req.id,
                event_type="DELIVERY_CANCELLED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                reason_digest=hashlib.sha256(cleaned_reason.encode()).hexdigest(),
                previous_status="APPROVED",
                new_status="PENDING_REVIEW",
            )
        )
        return {
            "delivery_id": delivery.id,
            "request_id": req.id,
            "status": delivery.status,
            "request_status": req.status,
            "version": delivery.version,
            "request_version": req.version,
            "trace_id": trace_id,
        }
