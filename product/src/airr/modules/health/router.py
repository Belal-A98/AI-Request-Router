"""Readiness requires an exact schema; operational claims require actual receipts."""

import json
import os
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, inspect, select, text

from ...core.dependencies import auth_admin, get_session_factory
from ...core.problem import APIProblem
from ...core.transactions import aware, database_now
from ...db import Base
from ..classification.budget import INSTANCE_BUDGET_KEY
from ..classification.config_service import _budget_snapshot, resolve_effective_ai_config
from ..delivery.models import Delivery
from ..jobs.models import Job
from .models import WorkerHeartbeat

SCHEMA_HEAD = "n8d6e0f1a233"
router = APIRouter()


def schema_ok(db):
    try:
        if db.scalar(text("SELECT version_num FROM alembic_version")) != SCHEMA_HEAD:
            return False
        inspector = inspect(db.connection())
        return all(
            set(table.columns.keys()) <= {c["name"] for c in inspector.get_columns(name)}
            for name, table in Base.metadata.tables.items()
        )
    except Exception:
        return False


@router.get("/health/live")
def live():
    return {"status": "alive"}


@router.get("/health/ready")
def ready(sf=Depends(get_session_factory)):
    try:
        with sf() as db:
            compatible = schema_ok(db)
    except Exception:
        compatible = False
    if not compatible:
        raise APIProblem(
            503, "DEPENDENCY_UNAVAILABLE", "Database migration or schema is incompatible"
        )
    return {"status": "ready"}


def backup_receipt(now):
    path = Path(os.environ.get("AIRR_BACKUP_RECEIPT", "/run/airr/backup-receipt.json"))
    try:
        from datetime import datetime

        receipt = json.loads(path.read_text(encoding="utf-8"))
        verified = aware(datetime.fromisoformat(receipt["restored_at"]))
        if (
            receipt["status"] != "RESTORE_VERIFIED"
            or not receipt.get("checksum")
            or receipt["schema_revision"] != SCHEMA_HEAD
            or not receipt.get("row_counts")
        ):
            raise ValueError()
        return {
            "status": "RESTORE_VERIFIED",
            "last_verified_at": verified.isoformat(),
            "stale": (now - verified).total_seconds() > 86400,
        }
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "NOT_CONFIGURED", "last_verified_at": None, "stale": True}


def retention_status(now):
    """A configured environment variable alone is not evidence of successful retention."""
    if not os.environ.get("AIRR_RETENTION_PROFILE"):
        return "NOT_CONFIGURED"
    try:
        from datetime import datetime

        path = Path(os.environ.get("AIRR_RETENTION_RECEIPT", "/run/airr/retention-health.json"))
        receipt = json.loads(path.read_text(encoding="utf-8"))
        finished = aware(datetime.fromisoformat(receipt["finished_at"]))
        if receipt.get("dry_run") is not False or receipt.get("retention_days") != 30:
            return "NOT_VERIFIED"
        age = (now - finished).total_seconds()
        return "CONFIGURED" if 0 <= age <= 172800 else "STALE"
    except (OSError, ValueError, KeyError, TypeError):
        return "NOT_VERIFIED"


@router.get("/api/v1/system/status", dependencies=[Depends(auth_admin)])
def system_status(request: Request, sf=Depends(get_session_factory)):
    with sf() as db:
        now = database_now(db)
        rows = db.scalars(
            select(WorkerHeartbeat).where(WorkerHeartbeat.last_seen_at >= now - timedelta(days=7))
        ).all()
        workers = [
            {
                "type": hb.kind,
                "instance_id": hb.worker_instance_id,
                "build_sha": hb.build_sha,
                "last_seen_at": aware(hb.last_seen_at).isoformat(),
                "stale": (now - aware(hb.last_seen_at)).total_seconds() > 60,
            }
            for hb in rows
        ]
        # A missing migration table is not treated as compatible.
        compatible = schema_ok(db)
        queues = {}
        for name, model in (("classification", Job), ("delivery", Delivery)):
            counts = dict(
                db.execute(select(model.status, func.count()).group_by(model.status)).all()
            )
            oldest = db.scalar(
                select(func.min(model.created_at)).where(
                    model.status.in_(["PENDING", "RETRY_WAITING"])
                )
            )
            age = max(0, int((now - aware(oldest)).total_seconds())) if oldest else None
            queues[name] = {
                "counts": counts,
                "oldest_pending_seconds": age,
                "oldest_pending_alert": age is not None and age > 300,
            }
        effective_ai = resolve_effective_ai_config(db, request.app.state.settings)
        ai_budget = _budget_snapshot(db, INSTANCE_BUDGET_KEY, effective_ai.llm_daily_budget)
        return {
            "build_sha": os.environ.get("AIRR_BUILD_SHA") or None,
            "schema_compatible": compatible,
            "alembic_version": SCHEMA_HEAD if compatible else None,
            "workers": workers,
            "missing_workers": [
                kind
                for kind in ("classifier", "delivery")
                if not any(w["type"] == kind and not w["stale"] for w in workers)
            ],
            "queues": queues,
            "ai_budget": ai_budget,
            "backup": backup_receipt(now),
            "retention_policy_status": retention_status(now),
            "flags": {
                "external_enabled": request.app.state.settings.enable_external_delivery,
                "llm_enabled": effective_ai.classifier_mode != "rules",
            },
            "trace_id": getattr(request.state, "trace_id", None),
        }
