"""Draft, preview, activate and suspend policies with optimistic concurrency."""

import hashlib
import json
from datetime import timedelta

from sqlalchemy import select

from ...core.problem import APIProblem
from ...core.transactions import aware, database_now, locked
from ..audit.models import AuditEvent
from ..classification.category_service import allowed_category_ids
from ..classification.config_lock import lock_ai_config
from ..classification.config_service import resolve_effective_ai_config
from ..destinations.models import Destination
from ..destinations.service import evaluate_destination_readiness
from ..sources.models import Source
from .engine import review, route
from .models import AutomationConfig, PolicyRevision, ProviderProfile
from .schemas import PolicyDocument, RouteRule


def digest(document):
    return hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def config(db, create=False):
    row = locked(db, AutomationConfig, "default")
    if row is None and create:
        row = AutomationConfig(id="default", version=0, draft=PolicyDocument().model_dump())
        db.add(row)
        db.flush()
    return row


def active(db, lock=False):
    row = config(db) if lock else db.get(AutomationConfig, "default")
    return (
        db.get(PolicyRevision, row.active_revision_id) if row and row.active_revision_id else None
    )


def references(db, document, settings, require_ready=False):
    doc = PolicyDocument.model_validate(document)
    categories = allowed_category_ids(db)
    versions = {}
    base = resolve_effective_ai_config(db, settings)
    for rule in [*doc.routing, *doc.review]:
        if not set(rule.match.categories) <= categories:
            raise APIProblem(422, "INVALID_INPUT", "Policy references unknown categories")
        for source_id in rule.match.source_ids:
            if db.get(Source, source_id) is None:
                raise APIProblem(422, "INVALID_INPUT", "Policy references an unknown source")
        ids = (
            [rule.profile_id, rule.fallback_profile_id]
            if isinstance(rule, RouteRule)
            else rule.profile_ids
        )
        for profile_id in filter(None, ids):
            profile = db.get(ProviderProfile, profile_id)
            if profile is None:
                raise APIProblem(
                    422, "INVALID_INPUT", "Policy references an unknown provider profile"
                )
            if require_ready and (
                not profile.enabled
                or not profile.operator_consent
                or not profile.api_key_ciphertext
                or not base.operator_consent
                or base.classifier_mode == "rules"
                or base.llm_daily_budget <= 0
            ):
                raise APIProblem(
                    409,
                    "PROFILE_NOT_READY",
                    "Profiles require enabled consent and a global AI budget",
                )
            versions[profile.id] = profile.version
    for rule in doc.review:
        if rule.destination_id:
            destination = db.get(Destination, rule.destination_id)
            if destination is None:
                raise APIProblem(422, "INVALID_INPUT", "Unknown destination")
            if (
                rule.destination_revision is not None
                and rule.destination_revision != destination.revision
            ):
                raise APIProblem(
                    409, "DESTINATION_CHANGED", "Refresh destination revision before activating"
                )
            rule.destination_revision = destination.revision
            if require_ready and not evaluate_destination_readiness(destination, settings)[0]:
                raise APIProblem(409, "DESTINATION_NOT_READY", "Automatic destination is not ready")
    return doc, versions


def view(sf):
    with sf() as db:
        row = db.get(AutomationConfig, "default")
        current = active(db)
        history = db.scalars(
            select(PolicyRevision).order_by(PolicyRevision.created_at.desc()).limit(20)
        ).all()
        return {
            "version": row.version if row else 0,
            "draft": row.draft if row else PolicyDocument().model_dump(),
            "active_revision_id": current.id if current else None,
            "active": current.document if current else None,
            "history": [
                {
                    "id": revision.id,
                    "created_at": aware(revision.created_at).isoformat(),
                    "document": revision.document,
                }
                for revision in history
            ],
        }


def save(sf, settings, expected_version, document, actor_id):
    with sf.begin() as db:
        lock_ai_config(db)
        row = config(db, True)
        if row.version != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh policy before saving")
        doc, _ = references(db, document, settings)
        row.draft, row.version = doc.model_dump(), row.version + 1
        row.preview_hash = row.preview_actor = row.preview_at = None
        db.add(AuditEvent(event_type="POLICY_DRAFT_SAVED", actor_type="admin", actor_id=actor_id))
    return view(sf)


def preview(sf, settings, expected_version, sample, actor_id):
    with sf.begin() as db:
        lock_ai_config(db)
        row = config(db, True)
        if row.version != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh saved draft before preview")
        doc, versions = references(db, row.draft, settings)
        selected = route(doc, sample)
        decision = review(doc, sample)
        if decision["action"] == "auto_approve" and decision.get("destination_id"):
            if not evaluate_destination_readiness(
                db.get(Destination, decision["destination_id"]), settings
            )[0]:
                decision = dict(
                    action="manual", reason="DESTINATION_NOT_READY", rule_id=decision["rule_id"]
                )
        row.preview_hash = digest({"document": doc.model_dump(), "profiles": versions})
        row.preview_actor, row.preview_at = actor_id, database_now(db)
        db.add(
            AuditEvent(
                event_type="POLICY_PREVIEWED",
                actor_type="admin",
                actor_id=actor_id,
                reason_digest=row.preview_hash,
                new_status=decision["action"],
            )
        )
        return {
            "version": row.version,
            "routing": selected.model_dump() if selected else None,
            "review": decision,
            "notice": "Simulation uses your supplied category, confidence and mode; no request is dispatched.",
        }


def activate(sf, settings, expected_version, actor_id):
    with sf.begin() as db:
        lock_ai_config(db)
        row = config(db, True)
        if row.version != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh policy before activation")
        doc, versions = references(db, row.draft, settings, require_ready=True)
        expected = digest({"document": doc.model_dump(), "profiles": versions})
        if (
            row.preview_hash != expected
            or row.preview_actor != actor_id
            or row.preview_at is None
            or database_now(db) - aware(row.preview_at) > timedelta(minutes=30)
        ):
            raise APIProblem(
                409,
                "PREVIEW_REQUIRED",
                "The same administrator must preview this exact draft within 30 minutes",
            )
        revision = PolicyRevision(
            document=doc.model_dump(), profile_versions=versions, actor_id=actor_id
        )
        db.add(revision)
        db.flush()
        row.active_revision_id, row.version = revision.id, row.version + 1
        row.preview_hash = None
        db.add(
            AuditEvent(
                event_type="POLICY_ACTIVATED",
                actor_type="admin",
                actor_id=actor_id,
                evidence_ref=revision.id,
            )
        )
    return view(sf)


def suspend(sf, expected_version, actor_id):
    with sf.begin() as db:
        lock_ai_config(db)
        row = config(db, True)
        if row.version != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Refresh policy before suspension")
        row.active_revision_id, row.version, row.preview_hash = None, row.version + 1, None
        db.add(AuditEvent(event_type="POLICY_SUSPENDED", actor_type="admin", actor_id=actor_id))
    return view(sf)
