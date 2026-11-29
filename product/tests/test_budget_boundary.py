"""An exhausted provider budget prevents network calls, including hybrid fallback."""

from dataclasses import replace
from unittest.mock import patch

from sqlalchemy import select

from airr.core.identifiers import now_utc
from airr.modules.classification.models import Classification, ProviderBudgetBucket
from airr.modules.classification.worker import process_classification_once
from airr.modules.requests.models import Request
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request


def test_exhausted_budget_does_not_call_provider(app):
    sf = app.state.test_sf
    settings = replace(
        app.state.settings,
        classifier_mode="llm",
        llm_api_key="synthetic",
        llm_daily_budget=50000,
        llm_reservation=50000,
        llm_input_cost=1,
        llm_output_cost=1,
        llm_price_reference="synthetic-test-only",
    )
    rid = create_request(
        sf,
        Intake(external_id="budget", subject="Invoice", message="Invoice"),
        dedupe_key=settings.dedupe_key,
    )["request_id"]
    with sf.begin() as db:
        db.add(
            ProviderBudgetBucket(
                provider_id="instance",
                day_utc=now_utc().date(),
                used_microunits=50000,
                limit_microunits=50000,
            )
        )
    with patch("airr.modules.classification.worker.LLMClassifier") as provider:
        assert process_classification_once(sf, settings)
        provider.assert_not_called()
    with sf() as db:
        assert db.get(Request, rid).status == "FAILED"
        assert (
            db.scalar(
                select(Classification).where(Classification.request_id == rid)
            ).fallback_reason
            == "PROVIDER_BUDGET_EXHAUSTED"
        )


def test_hybrid_budget_failure_has_a_separate_rules_proposal(app):
    sf = app.state.test_sf
    settings = replace(app.state.settings, classifier_mode="hybrid", llm_api_key="synthetic")
    rid = create_request(
        sf,
        Intake(external_id="fallback", subject="Invoice", message="Invoice"),
        dedupe_key=settings.dedupe_key,
    )["request_id"]
    with patch("airr.modules.classification.worker.LLMClassifier") as provider:
        assert process_classification_once(sf, settings)
        provider.assert_not_called()
    with sf() as db:
        rows = db.scalars(select(Classification).where(Classification.request_id == rid)).all()
        assert {r.status for r in rows} == {"FAILED", "VALID"}
        assert db.get(Request, rid).status == "PENDING_REVIEW"
