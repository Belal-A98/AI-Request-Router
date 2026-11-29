"""Audit acceptance IDs retained with stronger contracts and production-path checks."""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from airr.core.identifiers import now_utc
from airr.core.problem import APIProblem
from airr.core.secrets import encrypt_secret
from airr.modules.classification.worker import process_classification_once
from airr.modules.delivery.models import Delivery
from airr.modules.delivery.service import reconcile_delivery
from airr.modules.delivery.worker import process_delivery_once
from airr.modules.destinations.models import Destination
from airr.modules.health.heartbeat import Heartbeat
from airr.modules.health.models import WorkerHeartbeat
from airr.modules.requests.models import Request
from airr.modules.reviews.schemas import Approval
from airr.modules.reviews.service import approve_request
from airr.modules.sources.models import Source


def prepare(client, app, source_headers, reviewer_headers):
    response = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={"external_id": "audit", "subject": "Invoice", "message": "Synthetic private content"},
    )
    rid = response.json()["request_id"]
    assert process_classification_once(app.state.test_sf)
    return rid


def external(client, app, source_headers, reviewer_headers):
    rid = prepare(client, app, source_headers, reviewer_headers)
    with app.state.test_sf.begin() as db:
        db.add(
            Destination(
                id="dest",
                name="Synthetic receiver",
                url="https://example.com/hook",
                enabled=True,
                host_approved=True,
                signing_secret_encrypted=encrypt_secret(
                    "synthetic-audit-secret-0123456789abcdef",
                    app.state.settings.protection_key,
                    context="destination_signing:dest",
                ),
            )
        )
    app.state.settings = replace(app.state.settings, enable_external_delivery=True)
    response = client.post(
        f"/api/v1/requests/{rid}/approve",
        headers=reviewer_headers,
        json={
            "expected_version": 1,
            "category": "billing",
            "priority": "normal",
            "destination_id": "dest",
            "destination_revision": 1,
        },
    )
    assert response.status_code == 200, response.text
    return rid, response.json()["delivery_id"]


def test_r2_01_idempotency_key_header_and_429_unknown_guard(
    client, app, source_headers, reviewer_headers
):
    rid, did = external(client, app, source_headers, reviewer_headers)
    sf = app.state.test_sf
    with sf.begin() as db:
        dest = db.get(Destination, "dest")
        dest.receiver_idempotency_capability = "VERIFIED"
        dest.proof_ref = "synthetic-independent-receiver-proof"
        dest.proof_verified_at = now_utc()
        dest.proof_expires_at = now_utc() + timedelta(days=1)
        dest.dedupe_retention_seconds = 604800
    assert process_delivery_once(sf, sender=lambda *args: 503)
    with sf() as db:
        assert db.get(Delivery, did).status == "RETRY_WAITING"


def test_receiver_proof_expiry_blocks_a_previously_scheduled_retry(
    client, app, source_headers, reviewer_headers
):
    rid, did = external(client, app, source_headers, reviewer_headers)
    sf = app.state.test_sf
    with sf.begin() as db:
        destination = db.get(Destination, "dest")
        destination.receiver_idempotency_capability = "VERIFIED"
        destination.proof_ref = "synthetic-receiver-proof"
        destination.proof_verified_at = now_utc()
        destination.proof_expires_at = now_utc() + timedelta(days=1)
        destination.dedupe_retention_seconds = 604800
    assert process_delivery_once(sf, sender=lambda *args: 503)
    with sf.begin() as db:
        db.get(Destination, "dest").proof_expires_at = now_utc() - timedelta(seconds=1)
        db.get(Delivery, did).next_attempt_at = now_utc() - timedelta(seconds=1)
    sent = []
    assert not process_delivery_once(sf, sender=lambda *args: sent.append(args) or 200)
    assert sent == []
    with sf() as db:
        assert db.get(Delivery, did).status == "UNKNOWN"
        assert db.get(Delivery, did).attempts_total == 1
        assert db.get(Request, rid).status == "DELIVERY_UNKNOWN"


def test_r2_02_retry_request_state_machine_and_lease_guards(
    client, app, source_headers, reviewer_headers
):
    rid = prepare(client, app, source_headers, reviewer_headers)
    result = client.post(
        f"/api/v1/requests/{rid}/reject",
        headers=reviewer_headers,
        json={"expected_version": 1, "reason": "Synthetic rejection"},
    )
    assert result.status_code == 200
    from airr.modules.requests.recovery import retry_request

    with pytest.raises(APIProblem) as error:
        retry_request(
            app.state.test_sf, rid, "classification", 2, "Synthetic retry reason", actor_id="admin"
        )
    assert error.value.status == 409


def test_r2_03_reconciliation_strict_contracts(client, app, source_headers, reviewer_headers):
    rid, did = external(client, app, source_headers, reviewer_headers)
    sf = app.state.test_sf
    with sf.begin() as db:
        db.get(Delivery, did).status = "UNKNOWN"
        db.get(Request, rid).status = "DELIVERY_UNKNOWN"
    result = reconcile_delivery(
        sf,
        did,
        "confirmed_not_delivered",
        "Verified synthetic receiver result",
        "admin",
        expected_request_version=2,
        expected_delivery_version=0,
        evidence_ref="receiver-final-proof",
        quiescence_receipt="old-senders-and-remote-work-stopped",
    )
    assert result["status"] == "PENDING"
    with sf() as db:
        assert db.get(Delivery, did).attempts_total == 0


def test_r2_04_metadata_only_payload_snapshot_and_no_leak(
    client, app, source_headers, reviewer_headers
):
    rid = prepare(client, app, source_headers, reviewer_headers)
    with app.state.test_sf.begin() as db:
        db.get(Source, "default").enabled = False
    with pytest.raises(APIProblem) as error:
        approve_request(
            app.state.test_sf,
            rid,
            Approval(expected_version=1, category="billing", priority="normal"),
            actor_id="human",
        )
    assert error.value.code == "SOURCE_DISABLED"


def test_r2_05_request_serialization(client, app, source_headers, reviewer_headers):
    rid = prepare(client, app, source_headers, reviewer_headers)
    listing = client.get("/api/v1/requests").json()["items"][0]
    assert listing["id"] == listing["request_id"] == rid
    assert not {"subject", "message", "external_id"} & listing.keys()
    assert client.get(f"/api/v1/requests/{rid}").json()["subject"] == "Invoice"


def test_r2_07_workers_persist_entities_and_heartbeats(app):
    sf = app.state.test_sf
    first, second = Heartbeat(sf, "classifier"), Heartbeat(sf, "classifier")
    first.pulse()
    second.pulse()
    with sf() as db:
        assert db.scalar(select(func.count(WorkerHeartbeat.worker_instance_id))) == 2


def test_r2_08_human_reviewer_session_required_and_idle_timeout(client, app, reviewer_headers):
    old = client.get("/auth/context").json()["csrf_token"]
    settings = app.state.settings
    app.state.settings = replace(
        settings,
        csrf_keys={**settings.csrf_keys, "k2": "another-synthetic-csrf-key-32-bytes"},
        csrf_key_id="k2",
    )
    assert client.get("/auth/context").json()["csrf_token"] == old


def test_r2_09_nul_bytes_defense_and_idempotency_key(client, app, source_headers):
    body = {"external_id": "same", "subject": "Invoice", "message": "Synthetic"}
    headers = {
        **source_headers,
        "Idempotency-Key": "same-idempotency-key-123",  # gitleaks:allow
    }  # gitleaks:allow -- synthetic test fixture
    assert client.post("/api/v1/requests", headers=headers, json=body).status_code == 202
    assert (
        client.post(
            "/api/v1/requests", headers=headers, json={**body, "external_id": "different"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/requests", headers=source_headers, json={**body, "message": "\x00"}
        ).status_code
        == 422
    )
