"""Classify a draft-policy sample without creating a request or dispatching anything."""

from ...core.problem import APIProblem
from ..classification.category_service import load_categories
from ..classification.config_service import resolve_effective_ai_config
from ..classification.llm import LLMClassifier, prompt_cost_bound
from ..classification.probe_budget import charge_probe
from .engine import route
from .models import AutomationConfig, ProviderProfile
from .probe import test_profile
from .schemas import PolicyDocument
from .service import preview


def live_preview(sf, settings, expected_version, sample, actor_id):
    with sf() as db:
        row = db.get(AutomationConfig, "default")
        if row is None or row.version != expected_version:
            raise APIProblem(409, "VERSION_CONFLICT", "Save and refresh the draft before testing")
        rule = route(PolicyDocument.model_validate(row.draft), sample)
        base = resolve_effective_ai_config(db, settings)
        categories = load_categories(db, only_enabled=True)
        selected = db.get(ProviderProfile, rule.profile_id) if rule else None
        profile_version = selected.version if selected else None
    if rule:
        if selected is None:
            raise APIProblem(409, "PROFILE_NOT_READY", "Profile not found")
        probe = test_profile(
            sf, settings, selected.id, profile_version, sample.subject, sample.message
        )
        if not probe["ok"]:
            raise APIProblem(
                503,
                "PROVIDER_UNAVAILABLE",
                "Live draft preview failed; no activation proof was issued",
            )
        classified = sample.model_copy(
            update=dict(
                category=probe["category"],
                priority=probe["priority"],
                confidence=probe["confidence"],
                mode="llm",
                profile_id=selected.id,
                fallback=False,
            )
        )
    else:
        if not base.operator_consent or not base.llm_api_key or base.classifier_mode == "rules":
            raise APIProblem(
                422, "CONSENT_REQUIRED", "Live preview requires an enabled AI provider and consent"
            )
        if (
            prompt_cost_bound(
                sample.subject,
                sample.message,
                categories,
                base.llm_input_cost,
                base.llm_output_cost,
            )
            > base.llm_reservation
        ):
            raise APIProblem(
                422, "PRICE_NOT_CONFIGURED", "Reservation is insufficient for this sample"
            )
        charge_probe(sf, base, categories, model=base.llm_model, base_url=base.llm_base_url)
        try:
            proposal = LLMClassifier(
                base.llm_base_url,
                base.llm_api_key,
                base.llm_model,
                allow_private_endpoint=base.allow_private_endpoint,
            ).classify(sample.subject, sample.message, categories=categories)
        except Exception:
            raise APIProblem(
                503, "PROVIDER_UNAVAILABLE", "Live preview failed; no activation proof was issued"
            ) from None
        classified = sample.model_copy(
            update=dict(
                category=proposal.category,
                priority=proposal.priority,
                confidence=proposal.confidence,
                mode="llm",
                profile_id=None,
                fallback=False,
            )
        )
    with sf() as db:
        current = resolve_effective_ai_config(db, settings)
        latest = db.get(ProviderProfile, selected.id) if selected else None
        if current.config_version != base.config_version or (
            selected and (not latest or latest.version != profile_version)
        ):
            raise APIProblem(409, "PROFILE_CHANGED", "Provider changed during preview; try again")
    result = preview(sf, settings, expected_version, classified, actor_id)
    result["classification"] = classified.model_dump()
    result["notice"] = (
        "Live model sample; no request or delivery was created. Confidence is not measured accuracy."
    )
    return result
