"""Explicit recovery transitions that cannot bypass external reconciliation."""

import hashlib

from sqlalchemy import select

from ...core.problem import APIProblem
from ...core.transactions import database_now, locked
from ..audit.models import AuditEvent
from ..delivery.models import Delivery
from ..jobs.models import Job
from .models import Request


def retry_request(
    sf,
    request_id,
    kind,
    expected_version,
    reason,
    actor_id=None,
    trace_id=None,
    expected_delivery_version=None,
    evidence_ref=None,
    quiescence_receipt=None,
):
    if not actor_id or not 8 <= len(reason.strip()) <= 500:
        raise APIProblem(422, "INVALID_INPUT", "Named administrator and reason are required")
    with sf.begin() as db:
        req = locked(db, Request, request_id)
        if req is None:
            raise APIProblem(404, "NOT_FOUND", "Request not found")
        if req.version != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh the request")
        if req.redacted_at or req.status in {"COMPLETED", "REJECTED", "CLOSED_UNRESOLVED"}:
            raise APIProblem(409, "INVALID_STATE", "Terminal requests cannot be retried")
        if kind == "delivery":
            delivery = db.scalar(
                select(Delivery)
                .where(Delivery.request_id == req.id, Delivery.status != "CANCELLED")
                .with_for_update()
            )
            if delivery is None:
                raise APIProblem(404, "NOT_FOUND", "Delivery not found")
            if delivery.destination == "webhook":
                raise APIProblem(
                    409,
                    "RECONCILIATION_REQUIRED",
                    "External recovery requires formal evidence-based reconciliation",
                )
            if expected_delivery_version is None:
                raise APIProblem(422, "INVALID_INPUT", "Delivery version is required")
            if delivery.version != expected_delivery_version:
                raise APIProblem(409, "VERSION_CONFLICT", "Refresh the delivery")
            if delivery.status != "FAILED" or req.failure_stage != "delivery":
                raise APIProblem(409, "INVALID_STATE", "Delivery is not eligible for retry")
            delivery.status = "PENDING"
            delivery.version += 1
            delivery.blocked_reason = None
            req.status = "APPROVED"
        elif kind == "classification":
            job = db.scalar(
                select(Job)
                .where(Job.request_id == req.id, Job.kind == "classify")
                .with_for_update()
            )
            if (
                req.status != "FAILED"
                or req.failure_stage != "classification"
                or not job
                or job.status != "FAILED"
            ):
                raise APIProblem(
                    409, "INVALID_STATE", "Only failed classification work can be retried"
                )
            job.status = "PENDING"
            job.cycle_attempts = 0
            job.lease_token = None
            job.lease_expires_at = None
            job.next_run_at = database_now(db)
            job.version += 1
            req.status = "RECEIVED"
        else:
            raise APIProblem(422, "INVALID_INPUT", "Unsupported recovery kind")
        req.version += 1
        req.failure_stage = None
        db.add(
            AuditEvent(
                request_id=req.id,
                event_type="RETRY_REQUESTED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status=req.status,
                reason_digest=hashlib.sha256(reason.strip().encode()).hexdigest(),
            )
        )
        return {
            "request_id": req.id,
            "status": req.status,
            "version": req.version,
            "trace_id": trace_id,
        }
