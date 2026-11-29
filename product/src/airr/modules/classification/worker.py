"""Bounded classification with durable intent, hard reservation and lease fencing."""

from datetime import timedelta

from ...core.problem import APIProblem
from ...core.transactions import aware, database_now, locked
from ..audit.models import AuditEvent
from ..automation.runtime import maybe_approve, profile_still_current, select_provider
from ..jobs.claims import claim_next
from ..jobs.models import Job
from ..requests.models import Request
from ..sources.models import Source
from .budget import (
    mark_call_started,
    release_reservation,
    reserve,
    settle,
    sweep_stale_reservations,
)
from .category_service import load_categories
from .config_lock import lock_ai_config
from .config_service import resolve_effective_ai_config
from .llm import LLM_CALL_DEADLINE_SECONDS, LLMClassifier, prompt_cost_bound
from .models import AIBudgetReservation, Classification
from .rules import classify as classify_rules

_MIN_CALL_LEASE_BUFFER_SECONDS = 5.0


def _holds_valid_lease(job, token: str, now) -> bool:
    return (
        job is not None
        and job.status == "CLAIMED"
        and job.lease_token == token
        and job.lease_expires_at is not None
        and aware(job.lease_expires_at) > now
    )


def lock_request_source(db, request_id):
    reference = db.get(Request, request_id)
    if reference is not None:
        locked(db, Source, reference.source_id)
    return locked(db, Request, request_id)


def process_classification_once(sf, settings=None):
    sweep_stale_reservations(sf)
    with sf.begin() as db:
        claim = claim_next(db, Job)
    if claim is None:
        return False
    jid, rid, token = claim
    reservation_id, error = None, None
    effective = None
    active_categories = []
    with sf.begin() as db:
        lock_ai_config(db)
        req = lock_request_source(db, rid)
        job = locked(db, Job, jid)
        now = database_now(db)
        if not _holds_valid_lease(job, token, now):
            return False
        if req.status != "RECEIVED" or req.redacted_at:
            job.status = "FAILED"
            job.last_error_code = "REQUEST_STATE_CHANGED"
            job.lease_token = job.lease_expires_at = None
            return False
        effective = resolve_effective_ai_config(db, settings)
        selected = select_provider(db, settings, effective, req, job.cycle_attempts)
        effective = selected.effective
        active_categories = load_categories(db, only_enabled=True)
        mode = effective.classifier_mode
        job.attempts_total += 1
        job.cycle_attempts += 1
        job.version += 1
        job_version, request_version, attempt_no = job.version, req.version, job.attempts_total
        subject, message = req.subject, req.message
        if mode != "rules":
            try:
                if selected.error:
                    raise APIProblem(409, selected.error, "Configured provider route is not ready")
                if not effective.llm_api_key:
                    raise APIProblem(
                        503,
                        "API_KEY_NOT_CONFIGURED",
                        "Provider API key must be configured for AI classification",
                    )
                if not effective.operator_consent:
                    raise APIProblem(
                        503,
                        "CONSENT_REQUIRED",
                        "Operator consent is required for AI classification",
                    )
                upper = prompt_cost_bound(
                    subject,
                    message,
                    active_categories,
                    effective.llm_input_cost,
                    effective.llm_output_cost,
                    extra_instructions=selected.instructions,
                )
                if (
                    effective.llm_input_cost <= 0
                    or effective.llm_output_cost <= 0
                    or effective.llm_reservation < upper
                ):
                    raise APIProblem(
                        503,
                        "PRICE_NOT_CONFIGURED",
                        "A conservative provider upper bound is required",
                    )
                reservation_id = reserve(
                    db,
                    effective,
                    job,
                    request_id=rid,
                    attempt_no=attempt_no,
                    lease_token=token,
                    lease_expires_at=job.lease_expires_at,
                    now=now,
                )
            except APIProblem as exc:
                error = exc.code
    proposal, usage = None, None
    if mode == "rules":
        proposal = classify_rules(subject, message, categories=active_categories)
    elif error is None and reservation_id is not None:
        call_deadline = LLM_CALL_DEADLINE_SECONDS
        with sf.begin() as db:
            lock_ai_config(db)
            req = lock_request_source(db, rid)
            job = locked(db, Job, jid)
            res = locked(db, AIBudgetReservation, reservation_id)
            now = database_now(db)
            remaining = (
                (aware(job.lease_expires_at) - now).total_seconds()
                if job and job.lease_expires_at
                else 0.0
            )
            if (
                not _holds_valid_lease(job, token, now)
                or req.status != "RECEIVED"
                or req.redacted_at
                or job.version != job_version
                or req.version != request_version
                or res is None
                or res.status != "RESERVED"
                or not profile_still_current(db, selected)
                or resolve_effective_ai_config(db, settings).config_version
                != effective.config_version
                or remaining < _MIN_CALL_LEASE_BUFFER_SECONDS
            ):
                if res is not None and res.status == "RESERVED":
                    release_reservation(db, reservation_id, now=now)
                return False
            if not mark_call_started(db, reservation_id, now=now):
                return False
            call_deadline = min(LLM_CALL_DEADLINE_SECONDS, max(1.0, remaining - 2.0))
        try:
            provider_options = (
                {"extra_instructions": selected.instructions} if selected.instructions else {}
            )
            provider = LLMClassifier(
                effective.llm_base_url,
                effective.llm_api_key,
                effective.llm_model,
                timeout_seconds=call_deadline,
                allow_private_endpoint=effective.allow_private_endpoint,
                **provider_options,
            )
            proposal = provider.classify(subject, message, categories=active_categories)
            usage = getattr(provider, "usage", None)
        except ValueError:
            error = "INVALID_PROVIDER_OUTPUT"
        except Exception:
            error = "PROVIDER_UNAVAILABLE"
    original_error = error
    retry_profile = bool(
        error in {"PROVIDER_UNAVAILABLE", "INVALID_PROVIDER_OUTPUT"} and selected.fallback_available
    )
    if error and mode == "hybrid" and not retry_profile:
        proposal = classify_rules(subject, message, categories=active_categories)
    with sf.begin() as db:
        lock_ai_config(db)
        req = lock_request_source(db, rid)
        job = locked(db, Job, jid)
        now = database_now(db)
        if reservation_id:
            actual = None
            if isinstance(usage, dict) and all(
                type(usage.get(k)) is int and usage[k] >= 0
                for k in ("prompt_tokens", "completion_tokens")
            ):
                actual = (
                    usage["prompt_tokens"] * effective.llm_input_cost
                    + usage["completion_tokens"] * effective.llm_output_cost
                )
            settle(db, reservation_id, actual, request_id=rid, now=now)
        if (
            not _holds_valid_lease(job, token, now)
            or job.version != job_version
            or req.version != request_version
        ):
            return False
        if original_error:
            db.add(
                Classification(
                    request_id=rid,
                    **selected.classification_fields(),
                    attempt_no=attempt_no,
                    provider_mode="llm",
                    model_version=effective.llm_model,
                    prompt_version="v5.2.1",
                    status="INVALID" if original_error == "INVALID_PROVIDER_OUTPUT" else "FAILED",
                    fallback_reason=original_error,
                )
            )
        if proposal:
            # A fallback is a distinct proposal; preserve the failed provider attempt.
            if original_error:
                attempt_no += 1
            db.add(
                Classification(
                    request_id=rid,
                    **selected.classification_fields(),
                    attempt_no=attempt_no,
                    provider_mode="rules" if original_error or mode == "rules" else "llm",
                    model_version="rules-v1"
                    if original_error or mode == "rules"
                    else effective.llm_model,
                    prompt_version="v5.2.1",
                    proposed_category=proposal.category,
                    proposed_priority=proposal.priority,
                    reason=proposal.reason,
                    confidence=proposal.confidence,
                    status="VALID",
                    fallback_reason=original_error,
                )
            )
            req.category, req.priority, req.reason = (
                proposal.category,
                proposal.priority,
                proposal.reason,
            )
            req.classifier_mode = "hybrid_fallback" if original_error else mode
            req.status, req.failure_stage = "PENDING_REVIEW", None
            job.status = "DONE"
        elif job.cycle_attempts < 2 and error in {
            "INVALID_PROVIDER_OUTPUT",
            "PROVIDER_UNAVAILABLE",
        }:
            job.status = "PENDING"
            job.next_run_at = now + timedelta(seconds=5)
        else:
            job.status, req.status, req.failure_stage = "FAILED", "FAILED", "classification"
        job.last_error_code = original_error
        job.lease_token = job.lease_expires_at = None
        job.version += 1
        req.version += 1
        db.add(
            AuditEvent(
                request_id=rid,
                event_type="CLASSIFIED" if proposal else "CLASSIFICATION_FAILED",
                actor_type="worker",
                previous_status="RECEIVED",
                new_status=req.status,
            )
        )
        if proposal:
            db.flush()
            maybe_approve(
                db,
                settings,
                req,
                proposal,
                selected,
                had_failure=bool(original_error or job.attempts_total > 1),
            )
    return True
