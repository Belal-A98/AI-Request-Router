"""Regressions for evidence omission, stale workers and anonymous review."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from airr.core.identifiers import now_utc
from airr.core.problem import APIProblem
from airr.modules.delivery.models import Delivery
from airr.modules.delivery.service import reconcile_delivery
from airr.modules.delivery.sweeper import sweep_expired
from airr.modules.delivery.worker import process_delivery_once
from airr.modules.destinations.models import Destination
from airr.modules.requests.models import Request
from airr.modules.requests.recovery import retry_request
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request
from airr.modules.reviews.schemas import Approval
from airr.modules.reviews.service import approve_request


def approved(sf):
    rid = create_request(
        sf,
        Intake(external_id="recovery", subject="Synthetic", message="Synthetic"),
        dedupe_key="synthetic-dedupe-key-for-isolated-tests",
    )["request_id"]
    with sf.begin() as db:
        req = db.get(Request, rid)
        req.status = "PENDING_REVIEW"
        req.version = 1
        db.add(
            Destination(
                id="receiver",
                name="Receiver",
                url="https://example.invalid/hook",
                enabled=True,
                host_approved=True,
                signing_secret_encrypted="synthetic",
            )
        )
    approve_request(
        sf,
        rid,
        Approval(
            expected_version=1,
            category="billing",
            priority="normal",
            destination_id="receiver",
            destination_revision=1,
        ),
        actor_id="human",
    )
    with sf.begin() as db:
        delivery = db.scalar(select(Delivery).where(Delivery.request_id == rid))
        delivery.status = "UNKNOWN"
        return rid, delivery.id


@pytest.mark.parametrize(
    "decision", ["confirmed_delivered", "confirmed_not_delivered", "close_unresolved"]
)
def test_reconciliation_never_invents_missing_evidence(app, decision):
    sf = app.state.test_sf
    rid, did = approved(sf)
    with pytest.raises(APIProblem) as exc:
        reconcile_delivery(
            sf,
            did,
            decision,
            "Synthetic receiver verification",
            "human",
            expected_request_version=2,
            expected_delivery_version=0,
        )
    assert exc.value.code == "EVIDENCE_REQUIRED"


def test_negative_receiver_proof_also_requires_old_sender_quiescence(app):
    sf = app.state.test_sf
    rid, did = approved(sf)
    with pytest.raises(APIProblem) as exc:
        reconcile_delivery(
            sf,
            did,
            "confirmed_not_delivered",
            "Synthetic receiver verification",
            "human",
            expected_request_version=2,
            expected_delivery_version=0,
            evidence_ref="receipt",
        )
    assert exc.value.code == "QUIESCENCE_REQUIRED"


def test_expired_external_claim_cannot_bypass_reconciliation(app):
    sf = app.state.test_sf
    rid, did = approved(sf)
    with sf.begin() as db:
        delivery = db.get(Delivery, did)
        delivery.status = "CLAIMED"
        delivery.lease_expires_at = now_utc() - timedelta(seconds=1)
        delivery.lease_token = "old-sender"
    with pytest.raises(APIProblem) as exc:
        retry_request(sf, rid, "delivery", 2, "Retry expired external work", actor_id="human")
    assert exc.value.code == "RECONCILIATION_REQUIRED"


def test_internal_review_does_not_accept_shared_key(client, app):
    response = client.post(
        "/api/v1/requests/missing/approve",
        headers={"X-Reviewer-Key": app.state.settings.reviewer_key},
        json={"expected_version": 1, "category": "billing", "priority": "normal"},
    )
    assert response.status_code == 401


@pytest.mark.parametrize("http_code", [429, 500, 503, 302, 404])
def test_all_ambiguous_http_results_stop_without_receiver_proof(app, http_code):
    sf = app.state.test_sf
    rid, did = approved(sf)
    with sf.begin() as db:
        db.get(Delivery, did).status = "PENDING"
    assert process_delivery_once(sf, sender=lambda *args: http_code)
    with sf() as db:
        delivery = db.get(Delivery, did)
        assert delivery.status == "UNKNOWN"
        assert delivery.attempts_total == 1


def test_sender_receives_exact_approved_bytes_and_first_attempt_is_one(app):
    sf = app.state.test_sf
    rid, did = approved(sf)
    captured = []
    with sf.begin() as db:
        delivery = db.get(Delivery, did)
        delivery.status = "PENDING"
        approved_bytes = delivery.payload_canonical_bytes

    def sender(destination, delivery_id, body, secret):
        captured.append(body)
        return 200

    assert process_delivery_once(sf, sender=sender)
    assert captured == [approved_bytes]
    with sf() as db:
        assert db.get(Delivery, did).attempts_total == 1


def test_expired_sender_cannot_finalize_and_sweeper_records_unknown(app):
    sf = app.state.test_sf
    rid, did = approved(sf)
    with sf.begin() as db:
        db.get(Delivery, did).status = "PENDING"

    def delayed_sender(*args):
        with sf.begin() as db:
            db.get(Delivery, did).lease_expires_at = now_utc() - timedelta(seconds=2)
        return 200

    assert process_delivery_once(sf, sender=delayed_sender) is False
    assert sweep_expired(sf) == 1
    with sf() as db:
        assert db.get(Delivery, did).status == "UNKNOWN"
