"""Expired external claims are ambiguous, never automatically sent again."""

from sqlalchemy import select

from ...core.transactions import database_now, locked
from ..audit.models import AuditEvent
from ..requests.models import Request
from .models import Delivery, DeliveryAttempt


def sweep_expired(sf):
    with sf() as db:
        now = database_now(db)
        ids = db.execute(
            select(Delivery.id, Delivery.request_id)
            .where(
                Delivery.destination == "webhook",
                Delivery.status == "CLAIMED",
                Delivery.lease_expires_at <= now,
            )
            .limit(100)
        ).all()
    count = 0
    for did, rid in ids:
        with sf.begin() as db:
            req = locked(db, Request, rid)
            delivery = locked(db, Delivery, did)
            now = database_now(db)
            if delivery.status != "CLAIMED" or not delivery.lease_expires_at:
                continue
            from ...core.transactions import aware

            if aware(delivery.lease_expires_at) > now:
                continue
            delivery.status = "UNKNOWN"
            delivery.lease_token = delivery.lease_expires_at = None
            delivery.last_error_code = "EXPIRED_SENDER_LEASE"
            delivery.version += 1
            req.status, req.failure_stage = "DELIVERY_UNKNOWN", "delivery"
            req.version += 1
            attempt = db.scalar(
                select(DeliveryAttempt).where(
                    DeliveryAttempt.delivery_id == did, DeliveryAttempt.finished_at.is_(None)
                )
            )
            if attempt:
                attempt.finished_at, attempt.outcome, attempt.error_code = (
                    now,
                    "SEND_UNKNOWN",
                    "EXPIRED_SENDER_LEASE",
                )
            db.add(
                AuditEvent(
                    request_id=rid,
                    event_type="DELIVERY_UNKNOWN",
                    actor_type="worker",
                    previous_status="APPROVED",
                    new_status="DELIVERY_UNKNOWN",
                )
            )
            count += 1
    return count
