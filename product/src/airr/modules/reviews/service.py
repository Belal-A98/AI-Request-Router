"""Human decisions and immutable transactional delivery outbox."""

from sqlalchemy import update

from ...core.identifiers import new_id
from ...core.problem import APIProblem
from ...core.transactions import database_now, locked
from ..audit.models import AuditEvent
from ..classification.category_service import allowed_category_ids
from ..delivery.models import Delivery
from ..delivery.payload import approval_payload
from ..destinations.models import Destination
from ..destinations.service import evaluate_destination_readiness
from ..requests.models import Request
from ..sources.models import Source
from .schemas import Approval, Rejection


def approve_request(
    sf,
    request_id: str,
    payload: Approval,
    actor_id: str | None = None,
    trace_id: str | None = None,
    *,
    settings=None,
) -> dict:
    if not actor_id:
        raise APIProblem(403, "HUMAN_SESSION_REQUIRED", "A named reviewer is required")
    with sf.begin() as db:
        current = db.get(Request, request_id)
        if current is None:
            raise APIProblem(404, "NOT_FOUND", "Request not found")
        source = locked(db, Source, current.source_id)
        req = locked(db, Request, request_id)
        if not source or not source.enabled:
            raise APIProblem(409, "SOURCE_DISABLED", "Source is disabled")
        if req.status != "PENDING_REVIEW" or req.version != payload.expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Request changed; refresh before deciding")
        if payload.category not in allowed_category_ids(db, only_enabled=True):
            raise APIProblem(422, "INVALID_INPUT", "Unsupported category")
        destination = (
            locked(db, Destination, payload.destination_id) if payload.destination_id else None
        )
        if payload.destination_id and (not destination or not destination.enabled):
            raise APIProblem(409, "DESTINATION_CHANGED", "Destination is not enabled")
        if destination and payload.destination_revision != destination.revision:
            raise APIProblem(409, "DESTINATION_CHANGED", "Destination configuration changed")
        if destination is not None:
            ready, blocking_reasons = evaluate_destination_readiness(destination, settings)
            if not ready:
                raise APIProblem(
                    409,
                    "DESTINATION_NOT_READY",
                    "Destination is not ready for external delivery",
                    details=[{"code": code} for code in blocking_reasons],
                )
        return approve_locked(db, req, destination, payload, actor_id, trace_id)


def approve_locked(
    db,
    req,
    destination,
    payload,
    actor_id,
    trace_id=None,
    *,
    approval_mode="human",
    policy_revision=None,
):
    """Trusted transaction helper; callers own authentication, readiness and row locks."""
    now = database_now(db)
    delivery_id = new_id()
    snapshot, raw, digest, policy, fields = approval_payload(
        req,
        destination,
        payload,
        delivery_id,
        now,
        approval_mode=approval_mode,
        policy_revision=policy_revision,
    )
    changed = db.execute(
        update(Request)
        .where(
            Request.id == req.id,
            Request.version == payload.expected_version,
            Request.status == "PENDING_REVIEW",
        )
        .values(
            status="APPROVED",
            category=payload.category,
            priority=payload.priority,
            approved_by=actor_id if approval_mode == "human" else None,
            approval_mode=approval_mode,
            approval_policy_revision=policy_revision,
            approved_at=now,
            version=Request.version + 1,
        )
    ).rowcount
    if changed != 1:
        raise APIProblem(409, "VERSION_CONFLICT", "Request changed; refresh before deciding")
    db.add(
        Delivery(
            id=delivery_id,
            schema_version=snapshot["schema_version"],
            request_id=req.id,
            status="PENDING",
            destination="webhook" if destination else "internal",
            kind="webhook" if destination else "internal",
            destination_id=destination.id if destination else None,
            destination_revision=destination.revision if destination else None,
            payload_policy=policy,
            shared_fields=fields,
            payload_snapshot=snapshot,
            payload_canonical_bytes=raw,
            payload_sha256=digest,
        )
    )
    db.add(
        AuditEvent(
            request_id=req.id,
            event_type="APPROVED" if approval_mode == "human" else "AUTO_APPROVED",
            actor_type="reviewer" if approval_mode == "human" else "policy",
            actor_id=actor_id,
            evidence_ref=policy_revision,
            trace_id=trace_id,
            previous_status="PENDING_REVIEW",
            new_status="APPROVED",
        )
    )
    return {
        "request_id": req.id,
        "status": "APPROVED",
        "version": payload.expected_version + 1,
        "delivery_id": delivery_id,
        "trace_id": trace_id,
    }


def reject_request(
    sf,
    request_id: str,
    payload: Rejection,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    if not actor_id:
        raise APIProblem(403, "HUMAN_SESSION_REQUIRED", "A named reviewer is required")
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise APIProblem(422, "INVALID_INPUT", "Rejection reason is required")
    with sf.begin() as db:
        req = locked(db, Request, request_id)
        if req is None:
            raise APIProblem(404, "NOT_FOUND", "Request not found")
        changed = db.execute(
            update(Request)
            .where(
                Request.id == req.id,
                Request.version == payload.expected_version,
                Request.status == "PENDING_REVIEW",
            )
            .values(status="REJECTED", rejection_reason=reason, version=Request.version + 1)
        ).rowcount
        if changed != 1:
            raise APIProblem(409, "VERSION_CONFLICT", "Request changed; refresh before deciding")
        db.add(
            AuditEvent(
                request_id=req.id,
                event_type="REJECTED",
                actor_type="reviewer",
                actor_id=actor_id,
                trace_id=trace_id,
                previous_status="PENDING_REVIEW",
                new_status="REJECTED",
            )
        )
        return {
            "request_id": req.id,
            "status": "REJECTED",
            "version": payload.expected_version + 1,
            "trace_id": trace_id,
        }
