"""Phase 1B regression tests: job lease fencing, durable budget ledger, overrun, deadlines."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select

from airr.core.transactions import database_now
from airr.modules.audit.models import AuditEvent
from airr.modules.auth.service import create_user
from airr.modules.classification.budget import sweep_stale_reservations
from airr.modules.classification.llm import LLMClassifier
from airr.modules.classification.models import (
    AIBudgetReservation,
    Classification,
    ProviderBudgetBucket,
)
from airr.modules.classification.worker import process_classification_once
from airr.modules.jobs.models import Job
from airr.modules.requests.models import Request
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request


def _llm_settings(app, **overrides):
    defaults = dict(
        classifier_mode="llm",
        llm_base_url="https://provider.example.com/v1",
        llm_model="model-alpha",
        llm_api_key="synthetic-test-key-0000",
        llm_daily_budget=100_000,
        llm_reservation=50_000,
        llm_input_cost=1,
        llm_output_cost=1,
        llm_price_reference="synthetic-test-v1",
    )
    defaults.update(overrides)
    return replace(app.state.settings, **defaults)


def _mock_provider(prompt_tokens=100, completion_tokens=50):
    fake = MagicMock()
    fake.classify.return_value = SimpleNamespace(
        category="billing", priority="normal", confidence=0.95, reason="Synthetic classification"
    )
    fake.usage = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}
    return fake


def test_lost_lease_before_tx2_or_before_call_never_invokes_llm(app):
    sf = app.state.test_sf
    settings = _llm_settings(app)
    rid1 = create_request(
        sf,
        Intake(external_id="lease-loss-1", subject="Invoice", message="Need bill"),
        dedupe_key=settings.dedupe_key,
    )["request_id"]

    import airr.modules.classification.worker as cw

    orig_claim = cw.claim_next

    def steal_before_tx2(db, model, **kw):
        claimed = orig_claim(db, model, **kw)
        if claimed:
            jid, _, _ = claimed
            db.get(Job, jid).lease_token = "stolen-elsewhere"
        return claimed

    with (
        patch.object(cw, "claim_next", side_effect=steal_before_tx2),
        patch.object(cw, "LLMClassifier") as llm_cls,
    ):
        assert process_classification_once(sf, settings) is False
        assert llm_cls.call_count == 0
    with sf() as db:
        job = db.scalar(select(Job).where(Job.request_id == rid1))
        assert job.attempts_total == 0
        assert db.scalar(select(AIBudgetReservation)) is None
        assert db.scalar(select(ProviderBudgetBucket)) is None

    # Second case: lease is stolen right after TX2 reservation, before TX2.5 pre-call gate.
    with sf.begin() as db:
        job = db.scalar(select(Job).where(Job.request_id == rid1))
        job.status = "PENDING"
        job.lease_token = None
        job.lease_expires_at = None

    orig_mark = cw.mark_call_started

    def steal_before_call(db, reservation_id, now=None):
        res = db.get(AIBudgetReservation, reservation_id)
        db.get(Job, res.job_id).lease_token = "stolen-after-reserve"
        return orig_mark(db, reservation_id, now=now)

    # Re-verify via direct call where lease was replaced before TX2.5 opens:
    orig_reserve = cw.reserve

    def reserve_and_steal(db, eff, job, **kw):
        res_id = orig_reserve(db, eff, job, **kw)
        job.lease_token = "stolen-between-tx2-and-tx25"  # gitleaks:allow -- synthetic test fixture
        return res_id

    with (
        patch.object(cw, "reserve", side_effect=reserve_and_steal),
        patch.object(cw, "LLMClassifier") as llm_cls,
    ):
        assert process_classification_once(sf, settings) is False
        assert llm_cls.call_count == 0
    with sf() as db:
        res = db.scalar(select(AIBudgetReservation).where(AIBudgetReservation.request_id == rid1))
        assert res is not None and res.status == "RELEASED"
        bucket = db.scalar(select(ProviderBudgetBucket))
        assert bucket.reserved_microunits == 0
        assert bucket.used_microunits == 0


def test_crashed_worker_reconciles_reserved_vs_call_started_cleanly(app):
    sf = app.state.test_sf
    settings = _llm_settings(app, llm_daily_budget=100_000, llm_reservation=50_000)

    # Case A: Worker crashed while status='RESERVED' (pre-call non-start -> must RELEASE, not charge)
    rid_pre = create_request(
        sf,
        Intake(external_id="crash-pre", subject="Invoice", message="Pre-call crash"),
        dedupe_key=settings.dedupe_key,
    )["request_id"]
    with sf.begin() as db:
        now = database_now(db)
        past = now - timedelta(minutes=5)
        job = db.scalar(select(Job).where(Job.request_id == rid_pre))
        job.status = "CLAIMED"
        job.attempts_total = 1
        job.cycle_attempts = 1
        job.lease_token = "dead-pre"
        job.lease_expires_at = past
        db.add(
            ProviderBudgetBucket(
                provider_id="instance",
                day_utc=now.date(),
                reserved_microunits=50_000,
                used_microunits=0,
                overrun_microunits=0,
                limit_microunits=100_000,
                version=1,
            )
        )
        db.add(
            AIBudgetReservation(
                id="res-dead-pre",
                kind="classification",
                job_id=job.id,
                request_id=rid_pre,
                attempt_no=1,
                lease_token="dead-pre",
                lease_expires_at=past,
                provider_id="instance",
                model="model-alpha",
                day_utc=now.date(),
                status="RESERVED",
                reserved_microunits=50_000,
            )
        )

    provider = _mock_provider(prompt_tokens=120, completion_tokens=30)
    with patch("airr.modules.classification.worker.LLMClassifier", return_value=provider):
        assert process_classification_once(sf, settings) is True

    with sf() as db:
        dead_pre = db.get(AIBudgetReservation, "res-dead-pre")
        assert dead_pre.status == "RELEASED"
        bucket = db.scalar(select(ProviderBudgetBucket))
        assert bucket.reserved_microunits == 0
        assert bucket.used_microunits == 150
        assert db.get(Request, rid_pre).status == "PENDING_REVIEW"

    # Case B: Worker crashed AFTER CALL_STARTED -> must settle conservatively UNKNOWN_CHARGED
    rid_mid = create_request(
        sf,
        Intake(external_id="crash-mid", subject="Invoice", message="Mid-call crash"),
        dedupe_key=settings.dedupe_key,
    )["request_id"]
    with sf.begin() as db:
        now = database_now(db)
        past = now - timedelta(minutes=5)
        job2 = db.scalar(select(Job).where(Job.request_id == rid_mid))
        job2.status = "CLAIMED"
        job2.attempts_total = 1
        job2.cycle_attempts = 1
        job2.lease_token = "dead-mid"
        job2.lease_expires_at = past
        bucket = db.scalar(select(ProviderBudgetBucket))
        bucket.reserved_microunits = 50_000
        db.add(
            AIBudgetReservation(
                id="res-dead-mid",
                kind="classification",
                job_id=job2.id,
                request_id=rid_mid,
                attempt_no=1,
                lease_token="dead-mid",
                lease_expires_at=past,
                provider_id="instance",
                model="model-alpha",
                day_utc=now.date(),
                status="CALL_STARTED",
                call_started_at=past - timedelta(seconds=10),
                reserved_microunits=50_000,
            )
        )

    summary = sweep_stale_reservations(sf)
    assert summary["charged"] == 1
    with sf() as db:
        dead_mid = db.get(AIBudgetReservation, "res-dead-mid")
        assert dead_mid.status == "UNKNOWN_CHARGED"
        bucket = db.scalar(select(ProviderBudgetBucket))
        assert bucket.reserved_microunits == 0
        assert bucket.used_microunits == 50_150
        assert (
            db.scalar(select(AuditEvent).where(AuditEvent.event_type == "BUDGET_UNKNOWN_CHARGED"))
            is not None
        )


def test_model_switch_does_not_bypass_daily_instance_cap(client, app):
    sf = app.state.test_sf
    with sf.begin() as db:
        create_user(db, "admin-cap@example.invalid", "SyntheticPassword!123", "admin")
    login = client.post(
        "/auth/login",
        json={"email": "admin-cap@example.invalid", "password": "SyntheticPassword!123"},
    )
    csrf = {"X-CSRF-Token": login.json()["csrf_token"]}
    client.post("/auth/reauth", headers=csrf, json={"password": "SyntheticPassword!123"})

    save1 = client.put(
        "/api/v1/system/ai-config",
        headers=csrf,
        json={
            "expected_version": 0,
            "classifier_mode": "llm",
            "base_url": "https://provider.example.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "api_key": "sk-synthetic-first-key",
            "daily_budget_microunits": 60_000,
            "reservation_microunits": 40_000,
            "input_cost_microunits": 1,
            "output_cost_microunits": 1,
            "price_reference": "ref-1",
            "operator_consent": True,
        },
    )
    assert save1.status_code == 200

    rid1 = create_request(
        sf,
        Intake(external_id="cap-1", subject="Billing", message="Check invoice"),
        dedupe_key=app.state.settings.dedupe_key,
    )["request_id"]
    # Missing usage -> consumes full reservation 40_000
    fake1 = _mock_provider()
    fake1.usage = None
    with patch("airr.modules.classification.worker.LLMClassifier", return_value=fake1):
        assert process_classification_once(sf, app.state.settings) is True

    # Operator switches model from gpt-4o-mini -> gemini-2.5-flash; daily consumption persists!
    save2 = client.put(
        "/api/v1/system/ai-config",
        headers=csrf,
        json={
            "expected_version": 1,
            "classifier_mode": "llm",
            "base_url": "https://provider.example.com/v1",
            "model": "gemini-2.5-flash",
            "allow_private_endpoint": False,
            "daily_budget_microunits": 60_000,
            "reservation_microunits": 40_000,
            "input_cost_microunits": 1,
            "output_cost_microunits": 1,
            "price_reference": "ref-2",
            "operator_consent": True,
        },
    )
    assert save2.status_code == 200
    assert save2.json()["budget_today"]["used_microunits"] == 40_000

    rid2 = create_request(
        sf,
        Intake(external_id="cap-2", subject="Billing", message="Second invoice"),
        dedupe_key=app.state.settings.dedupe_key,
    )["request_id"]
    with patch("airr.modules.classification.worker.LLMClassifier") as llm_cls:
        assert process_classification_once(sf, app.state.settings) is True
        assert llm_cls.call_count == 0
    with sf() as db:
        cls2 = db.scalar(select(Classification).where(Classification.request_id == rid2))
        assert cls2.fallback_reason == "PROVIDER_BUDGET_EXHAUSTED"
        assert db.get(Request, rid1).status == "PENDING_REVIEW"


def test_overrun_is_not_capped_blocks_subsequent_calls_and_alerts(client, app):
    sf = app.state.test_sf
    with sf.begin() as db:
        create_user(db, "admin-overrun@example.invalid", "SyntheticPassword!123", "admin")
    login = client.post(
        "/auth/login",
        json={"email": "admin-overrun@example.invalid", "password": "SyntheticPassword!123"},
    )
    csrf = {"X-CSRF-Token": login.json()["csrf_token"]}
    client.post("/auth/reauth", headers=csrf, json={"password": "SyntheticPassword!123"})
    client.put(
        "/api/v1/system/ai-config",
        headers=csrf,
        json={
            "expected_version": 0,
            "classifier_mode": "llm",
            "base_url": "https://provider.example.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "api_key": "sk-synthetic-overrun-key",
            "daily_budget_microunits": 50_000,
            "reservation_microunits": 30_000,
            "input_cost_microunits": 10,
            "output_cost_microunits": 10,
            "price_reference": "ref-overrun",
            "operator_consent": True,
        },
    )

    rid1 = create_request(
        sf,
        Intake(external_id="overrun-1", subject="Invoice", message="Short"),
        dedupe_key=app.state.settings.dedupe_key,
    )["request_id"]
    # Prompt + completion tokens cost 4000*10 + 2000*10 = 60_000 > 30_000 reserved > 50_000 cap!
    fake = _mock_provider(prompt_tokens=4000, completion_tokens=2000)
    with patch("airr.modules.classification.worker.LLMClassifier", return_value=fake):
        assert process_classification_once(sf, app.state.settings) is True

    with sf() as db:
        bucket = db.scalar(select(ProviderBudgetBucket))
        assert bucket.used_microunits == 60_000
        assert bucket.reserved_microunits == 0
        assert bucket.overrun_microunits == 30_000
        res = db.scalar(select(AIBudgetReservation).where(AIBudgetReservation.request_id == rid1))
        assert res.settled_microunits == 60_000
        assert res.overrun_microunits == 30_000
        assert (
            db.scalar(select(AuditEvent).where(AuditEvent.event_type == "BUDGET_OVERRUN_RECORDED"))
            is not None
        )

    cfg_view = client.get("/api/v1/system/ai-config", headers=csrf).json()
    assert cfg_view["budget_today"]["overrun_microunits"] == 30_000
    assert cfg_view["budget_today"]["overrun_alert"] is True
    sys_view = client.get("/api/v1/system/status", headers=csrf).json()
    assert sys_view["ai_budget"]["overrun_alert"] is True

    # Next request must be blocked immediately
    create_request(
        sf,
        Intake(external_id="overrun-2", subject="Invoice", message="Blocked"),
        dedupe_key=app.state.settings.dedupe_key,
    )
    with patch("airr.modules.classification.worker.LLMClassifier") as llm_cls:
        assert process_classification_once(sf, app.state.settings) is True
        assert llm_cls.call_count == 0


def test_llm_deadline_stops_slow_drip_response(monkeypatch):
    import time

    from airr.modules.classification import llm as llm_mod

    class SlowResp:
        def read(self, n):
            time.sleep(0.03)
            return b'{"choices":[{"message":{"content":"x"}}]}'

        def close(self):
            pass

    class SlowConn:
        sock = None

        def close(self):
            pass

    def slow_open(req, *, timeout, deadline=None):
        return llm_mod.PinnedProviderResponse(SlowResp(), SlowConn(), deadline=deadline)

    monkeypatch.setattr(llm_mod, "open_provider", slow_open)
    clf = LLMClassifier("https://provider.example.com/v1", "sk-test", deadline_seconds=0.04)
    with pytest.raises(TimeoutError, match="PROVIDER_DEADLINE_EXCEEDED"):
        clf.classify("Subject", "Message")
