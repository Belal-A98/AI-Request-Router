"""Runtime BYOK AI configuration encryption, validation, resolution, and live testing."""

import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...core.identifiers import now_utc
from ...core.problem import APIProblem
from ...core.secrets import decrypt_secret, encrypt_secret
from ...core.transactions import database_now
from ..audit.models import AuditEvent
from ..destinations.validation import resolved_public_ips, validate_destination_url
from .budget import INSTANCE_BUDGET_KEY
from .category_service import load_categories
from .config_lock import lock_ai_config
from .llm import LLMClassifier
from .models import AIProviderConfig, ProviderBudgetBucket
from .probe_budget import PROBE_MESSAGE, PROBE_SUBJECT, charge_probe

_SECRET_CONTEXT = "ai_provider_config:api_key"


@dataclass(frozen=True)
class EffectiveAIConfig:
    source: str
    classifier_mode: str
    llm_base_url: str
    llm_model: str
    allow_private_endpoint: bool
    llm_api_key: str
    llm_daily_budget: int
    llm_reservation: int
    llm_input_cost: int
    llm_output_cost: int
    llm_price_reference: str
    operator_consent: bool
    config_version: int = 0


def validate_ai_base_url(url: str, *, allow_private_endpoint: bool) -> str:
    if not isinstance(url, str):
        raise ValueError("Invalid AI provider URL")
    cleaned = url.strip().rstrip("/")
    if not 8 <= len(cleaned) <= 500 or "\\" in cleaned or any(ord(c) < 33 for c in cleaned):
        raise ValueError("Invalid AI provider URL")
    parsed = urlsplit(cleaned)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid AI provider URL")
    if not allow_private_endpoint:
        return validate_destination_url(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Private AI endpoints require http or https")
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise ValueError("Invalid port")
    return cleaned


def resolve_effective_ai_config(db, settings=None) -> EffectiveAIConfig:
    row = db.get(AIProviderConfig, "default")
    if row is not None:
        api_key = ""
        if row.api_key_ciphertext:
            if not settings or not settings.protection_key:
                raise APIProblem(
                    503,
                    "PROTECTION_UNAVAILABLE",
                    "Server protection key is unavailable",
                )
            try:
                api_key = decrypt_secret(
                    row.api_key_ciphertext, settings.protection_key, context=_SECRET_CONTEXT
                )
            except ValueError:
                raise APIProblem(
                    503,
                    "CONFIG_DECRYPT_FAILED",
                    "Stored provider credential cannot be verified",
                ) from None
        return EffectiveAIConfig(
            source="database",
            config_version=row.version,
            classifier_mode=row.classifier_mode,
            llm_base_url=row.base_url,
            llm_model=row.model,
            allow_private_endpoint=row.allow_private_endpoint,
            llm_api_key=api_key,
            llm_daily_budget=row.daily_budget_microunits,
            llm_reservation=row.reservation_microunits,
            llm_input_cost=row.input_cost_microunits,
            llm_output_cost=row.output_cost_microunits,
            llm_price_reference=row.price_reference,
            operator_consent=row.operator_consent,
        )
    if settings is None:
        return EffectiveAIConfig(
            source="environment",
            classifier_mode="rules",
            llm_base_url="https://api.openai.com/v1",
            llm_model="",
            allow_private_endpoint=False,
            llm_api_key="",
            llm_daily_budget=0,
            llm_reservation=0,
            llm_input_cost=0,
            llm_output_cost=0,
            llm_price_reference="",
            operator_consent=False,
        )
    return EffectiveAIConfig(
        source="environment",
        classifier_mode=settings.classifier_mode,
        llm_base_url=settings.llm_base_url,
        llm_model=settings.llm_model,
        allow_private_endpoint=False,
        llm_api_key=settings.llm_api_key,
        llm_daily_budget=settings.llm_daily_budget,
        llm_reservation=settings.llm_reservation,
        llm_input_cost=settings.llm_input_cost,
        llm_output_cost=settings.llm_output_cost,
        llm_price_reference=settings.llm_price_reference,
        operator_consent=settings.classifier_mode != "rules",
    )


def _budget_snapshot(db, provider_id: str, limit: int) -> dict:
    today = database_now(db).date()
    bucket = db.scalar(
        select(ProviderBudgetBucket).where(
            ProviderBudgetBucket.provider_id == provider_id,
            ProviderBudgetBucket.day_utc == today,
        )
    )
    if bucket is None:
        return {
            "day_utc": today.isoformat(),
            "used_microunits": 0,
            "reserved_microunits": 0,
            "overrun_microunits": 0,
            "limit_microunits": limit,
            "overrun_alert": False,
        }
    return {
        "day_utc": bucket.day_utc.isoformat(),
        "used_microunits": bucket.used_microunits,
        "reserved_microunits": bucket.reserved_microunits,
        "overrun_microunits": bucket.overrun_microunits,
        "limit_microunits": limit,
        "overrun_alert": bucket.overrun_microunits > 0,
    }


def _config_dict(
    row: AIProviderConfig | None,
    effective: EffectiveAIConfig,
    budget_today: dict,
    trace_id: str | None = None,
) -> dict:
    return {
        "source": effective.source,
        "classifier_mode": effective.classifier_mode,
        "base_url": effective.llm_base_url,
        "model": effective.llm_model,
        "allow_private_endpoint": effective.allow_private_endpoint,
        "api_key_configured": bool(effective.llm_api_key),
        "daily_budget_microunits": effective.llm_daily_budget,
        "reservation_microunits": effective.llm_reservation,
        "input_cost_microunits": effective.llm_input_cost,
        "output_cost_microunits": effective.llm_output_cost,
        "price_reference": effective.llm_price_reference,
        "operator_consent": effective.operator_consent,
        "version": row.version if row is not None else 0,
        "updated_at": row.updated_at.isoformat() if row is not None and row.updated_at else None,
        "budget_today": budget_today,
        "trace_id": trace_id,
    }


def get_ai_config_view(sf, settings, trace_id: str | None = None) -> dict:
    with sf() as db:
        row = db.get(AIProviderConfig, "default")
        effective = resolve_effective_ai_config(db, settings)
        budget = _budget_snapshot(db, INSTANCE_BUDGET_KEY, effective.llm_daily_budget)
        return _config_dict(row, effective, budget, trace_id)


def save_ai_config(
    sf,
    settings,
    *,
    expected_version: int,
    classifier_mode: str,
    base_url: str,
    model: str,
    allow_private_endpoint: bool,
    api_key: str | None,
    clear_api_key: bool,
    daily_budget_microunits: int,
    reservation_microunits: int,
    input_cost_microunits: int,
    output_cost_microunits: int,
    price_reference: str,
    operator_consent: bool,
    actor_id: str | None,
    trace_id: str | None,
) -> dict:
    if classifier_mode not in {"rules", "llm", "hybrid"}:
        raise APIProblem(422, "INVALID_INPUT", "Unsupported classifier mode")
    normalized_model = model.strip()
    if not normalized_model or len(normalized_model) > 120:
        raise APIProblem(422, "INVALID_INPUT", "Invalid model identifier")
    normalized_ref = price_reference.strip()
    if len(normalized_ref) > 120:
        raise APIProblem(422, "INVALID_INPUT", "Invalid price reference")
    try:
        normalized_url = validate_ai_base_url(
            base_url, allow_private_endpoint=allow_private_endpoint
        )
    except ValueError:
        raise APIProblem(422, "INVALID_PROVIDER_URL", "AI provider URL is not allowed") from None

    new_key = api_key.strip() if isinstance(api_key, str) else None
    if new_key == "":
        new_key = None
    if new_key is not None and len(new_key) < 8:
        raise APIProblem(422, "INVALID_INPUT", "Provider API key is too short")

    with sf.begin() as db:
        lock_ai_config(db)
        row = db.scalar(
            select(AIProviderConfig).where(AIProviderConfig.id == "default").with_for_update()
        )
        current_version = row.version if row is not None else 0
        if current_version != expected_version:
            raise APIProblem(
                409,
                "VERSION_CONFLICT",
                "Configuration changed. Refresh before trying again.",
            )
        if clear_api_key:
            ciphertext = None
        elif new_key is not None:
            ciphertext = encrypt_secret(new_key, settings.protection_key, context=_SECRET_CONTEXT)
        elif row is not None:
            if row.base_url != normalized_url and row.api_key_ciphertext:
                raise APIProblem(
                    422,
                    "NEW_CREDENTIAL_REQUIRED",
                    "Changing provider URL requires a new key or explicit key removal",
                )
            ciphertext = row.api_key_ciphertext
        else:
            ciphertext = None

        if classifier_mode != "rules":
            if not ciphertext:
                raise APIProblem(422, "API_KEY_REQUIRED", "Live AI mode requires a configured key")
            if not operator_consent:
                raise APIProblem(
                    422,
                    "CONSENT_REQUIRED",
                    "Operator consent is required before enabling external or live AI",
                )
            if (
                daily_budget_microunits <= 0
                or reservation_microunits <= 0
                or input_cost_microunits <= 0
                or output_cost_microunits <= 0
                or not normalized_ref
            ):
                raise APIProblem(
                    422,
                    "BUDGET_NOT_CONFIGURED",
                    "Positive daily budget, reservation, and pricing are required for AI mode",
                )

        now = now_utc()
        if row is None:
            row = AIProviderConfig(
                id="default",
                classifier_mode=classifier_mode,
                base_url=normalized_url,
                model=normalized_model,
                allow_private_endpoint=allow_private_endpoint,
                api_key_ciphertext=ciphertext,
                daily_budget_microunits=daily_budget_microunits,
                reservation_microunits=reservation_microunits,
                input_cost_microunits=input_cost_microunits,
                output_cost_microunits=output_cost_microunits,
                price_reference=normalized_ref,
                operator_consent=operator_consent,
                version=1,
                updated_by=actor_id,
                updated_at=now,
            )
            try:
                db.add(row)
                db.flush()
            except IntegrityError:
                raise APIProblem(409, "VERSION_CONFLICT", "Configuration changed") from None
        else:
            row.classifier_mode = classifier_mode
            row.base_url = normalized_url
            row.model = normalized_model
            row.allow_private_endpoint = allow_private_endpoint
            row.api_key_ciphertext = ciphertext
            row.daily_budget_microunits = daily_budget_microunits
            row.reservation_microunits = reservation_microunits
            row.input_cost_microunits = input_cost_microunits
            row.output_cost_microunits = output_cost_microunits
            row.price_reference = normalized_ref
            row.operator_consent = operator_consent
            row.version += 1
            row.updated_by = actor_id
            row.updated_at = now

        db.add(
            AuditEvent(
                request_id=None,
                event_type="AI_CONFIG_UPDATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status=classifier_mode,
            )
        )
        effective = resolve_effective_ai_config(db, settings)
        budget = _budget_snapshot(db, INSTANCE_BUDGET_KEY, effective.llm_daily_budget)
        return _config_dict(row, effective, budget, trace_id)


def test_ai_connection(
    sf,
    settings,
    *,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    allow_private_endpoint: bool | None = None,
    actor_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    with sf() as db:
        effective = resolve_effective_ai_config(db, settings)
        active_categories = load_categories(db, only_enabled=True)
    resolved_private = (
        allow_private_endpoint
        if allow_private_endpoint is not None
        else effective.allow_private_endpoint
    )
    resolved_url_raw = base_url if base_url is not None else effective.llm_base_url
    resolved_model = (model if model is not None else effective.llm_model).strip()
    candidate_key = api_key.strip() if isinstance(api_key, str) and api_key.strip() else None
    if (
        candidate_key is None
        and resolved_url_raw.rstrip("/") != effective.llm_base_url.rstrip("/")
        and effective.llm_api_key
    ):
        raise APIProblem(
            422, "NEW_CREDENTIAL_REQUIRED", "Supply a new key when testing another provider URL"
        )
    resolved_key = candidate_key or effective.llm_api_key

    if not resolved_model:
        raise APIProblem(422, "INVALID_INPUT", "Invalid model identifier")
    try:
        resolved_url = validate_ai_base_url(
            resolved_url_raw, allow_private_endpoint=resolved_private
        )
    except ValueError:
        raise APIProblem(422, "INVALID_PROVIDER_URL", "AI provider URL is not allowed") from None
    if not resolved_key:
        raise APIProblem(422, "API_KEY_REQUIRED", "Provider API key is required for testing")

    if not resolved_private:
        try:
            resolved_public_ips(resolved_url)
        except ValueError:
            with sf.begin() as db:
                db.add(
                    AuditEvent(
                        request_id=None,
                        event_type="AI_CONNECTION_TESTED",
                        actor_type="admin",
                        actor_id=actor_id,
                        trace_id=trace_id,
                        new_status="SSRF_BLOCKED",
                    )
                )
            return {
                "ok": False,
                "error_code": "SSRF_BLOCKED",
                "latency_ms": 0,
                "trace_id": trace_id,
            }

    charge_probe(sf, effective, active_categories, model=resolved_model, base_url=resolved_url)
    started = time.monotonic()
    classifier = LLMClassifier(
        base_url=resolved_url,
        api_key=resolved_key,
        model=resolved_model,
        timeout_seconds=10.0,
        allow_private_endpoint=resolved_private,
    )
    try:
        proposal = classifier.classify(
            PROBE_SUBJECT,
            PROBE_MESSAGE,
            categories=active_categories,
        )
        latency_ms = max(1, int((time.monotonic() - started) * 1000))
        usage = classifier.usage if isinstance(classifier.usage, dict) else {}
        status = "OK"
        result = {
            "ok": True,
            "error_code": None,
            "latency_ms": latency_ms,
            "category": proposal.category,
            "priority": proposal.priority,
            "confidence": proposal.confidence,
            "reason": proposal.reason,
            "prompt_tokens": usage.get("prompt_tokens")
            if isinstance(usage.get("prompt_tokens"), int)
            else None,
            "completion_tokens": usage.get("completion_tokens")
            if isinstance(usage.get("completion_tokens"), int)
            else None,
            "trace_id": trace_id,
        }
    except ValueError:
        latency_ms = max(1, int((time.monotonic() - started) * 1000))
        status = "INVALID_PROVIDER_OUTPUT"
        result = {
            "ok": False,
            "error_code": status,
            "latency_ms": latency_ms,
            "trace_id": trace_id,
        }
    except Exception:
        latency_ms = max(1, int((time.monotonic() - started) * 1000))
        status = "PROVIDER_UNAVAILABLE"
        result = {
            "ok": False,
            "error_code": status,
            "latency_ms": latency_ms,
            "trace_id": trace_id,
        }
    with sf.begin() as db:
        db.add(
            AuditEvent(
                request_id=None,
                event_type="AI_CONNECTION_TESTED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status=status,
            )
        )
    return result
