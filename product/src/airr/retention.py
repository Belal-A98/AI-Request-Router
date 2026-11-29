"""Operator-only terminal text erasure; identifiers remain protected by keyed tombstones."""

import argparse
import json
import os
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, update

from .core.transactions import aware, database_now, locked
from .db import make_engine, make_session_factory
from .modules.audit.models import AuditEvent
from .modules.classification.models import Classification
from .modules.delivery.models import Delivery
from .modules.jobs.models import Job
from .modules.requests.models import Request

TERMINAL = {"COMPLETED", "REJECTED", "CLOSED_UNRESOLVED"}


def purge_terminal(sf, days=30, apply=False):
    if days < 1:
        raise ValueError("Retention must be at least one day")
    with sf() as db:
        cutoff = database_now(db) - timedelta(days=days)
        ids = db.scalars(
            select(Request.id)
            .where(
                Request.status.in_(TERMINAL),
                Request.updated_at < cutoff,
                Request.redacted_at.is_(None),
                Request.legal_hold.is_(False),
                Request.external_id_digest.is_not(None),
            )
            .order_by(Request.id)
            .limit(1000)
        ).all()
    eligible = purged = 0
    for rid in ids:
        with sf.begin() as db:
            req = locked(db, Request, rid)
            active = db.scalar(
                select(Job.id)
                .where(Job.request_id == rid, Job.status.in_(["PENDING", "CLAIMED"]))
                .limit(1)
            )
            deliveries = db.scalars(
                select(Delivery).where(Delivery.request_id == rid).with_for_update()
            ).all()
            if (
                req.status not in TERMINAL
                or req.updated_at is None
                or aware(req.updated_at) >= cutoff
                or req.external_id_digest is None
                or req.legal_hold
                or req.redacted_at
                or active
                or any(
                    delivery.status not in {"SENT", "CLOSED_UNRESOLVED", "CANCELLED"}
                    for delivery in deliveries
                )
            ):
                continue
            eligible += 1
            if not apply:
                continue
            now = database_now(db)
            req.subject = req.message = "[redacted]"
            req.external_id = "retained-" + req.id
            req.reason = req.rejection_reason = None
            req.redacted_at = now
            db.execute(
                update(Classification).where(Classification.request_id == rid).values(reason=None)
            )
            req.version += 1
            for delivery in deliveries:
                if delivery.redacted_at is None:
                    delivery.payload_snapshot = delivery.payload_canonical_bytes = None
                    delivery.redacted_at = now
                    delivery.version += 1
            db.add(
                AuditEvent(
                    request_id=rid, event_type="TERMINAL_TEXT_REDACTED", actor_type="operator"
                )
            )
            purged += 1
    return {"dry_run": not apply, "eligible": eligible, "purged": purged, "retention_days": days}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--receipt", required=True)
    args = parser.parse_args()
    if args.apply and not os.environ.get("AIRR_RETENTION_PROFILE"):
        raise SystemExit("An approved retention profile is required before erasure")
    engine = make_engine(os.environ["DATABASE_URL"])
    try:
        result = purge_terminal(make_session_factory(engine), args.days, args.apply)
        Path(args.receipt).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
