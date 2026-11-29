"""Public behavior tests: authorization, transactions, precedence and concurrency."""

import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from airr_showcase.app import create_app
from airr_showcase.contracts import Decision, Policy, Sample
from airr_showcase.store import Conflict

PASSWORD = "public-showcase-test-password"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "sample.sqlite", PASSWORD)


def sign_in(client):
    result = client.post("/api/login", json={"password": PASSWORD})
    assert result.status_code == 200
    return {"X-CSRF-Token": result.json()["csrf"]}


@pytest.fixture
def client(app):
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        client.headers.update(sign_in(client))
        yield client


def create(client, key="sample-1", subject="Invoice copy", message="Please send my invoice."):
    response = client.post(
        "/api/requests", json={"external_id": key, "subject": subject, "message": message}
    )
    assert response.status_code == 201, response.text
    return response.json()["request"]


def activate(client):
    policy = client.get("/api/policy").json()
    response = client.post(
        "/api/policy/preview",
        json={
            "expected_version": policy["version"],
            "sample": {"subject": "Invoice copy", "message": "Please send invoice."},
        },
    )
    assert response.status_code == 200
    assert response.json()["decision"]["action"] == "auto_approve"
    active = client.post("/api/policy/activate", json={"expected_version": policy["version"]})
    assert active.status_code == 200
    return active.json()


def test_access_csrf_origin_cookie_and_logout(app, client):
    anonymous = TestClient(app, headers={"Origin": "http://testserver"})
    assert anonymous.get("/api/requests").status_code == 401
    assert (
        anonymous.post(
            "/api/login", json={"password": PASSWORD}, headers={"Origin": "https://evil.invalid"}
        ).status_code
        == 403
    )
    payload = {"external_id": "csrf", "subject": "Invoice", "message": "Invoice"}
    assert (
        client.post("/api/requests", json=payload, headers={"X-CSRF-Token": "invalid"}).status_code
        == 403
    )
    assert client.get("/health", headers={"Host": "attacker.invalid"}).status_code == 403
    assert client.post("/api/logout").status_code == 200
    assert client.get("/api/requests").status_code == 401


def test_login_rate_limit_and_no_password_echo(app):
    client = TestClient(app, headers={"Origin": "http://testserver"})
    for _ in range(10):
        assert client.post("/api/login", json={"password": "incorrect"}).status_code == 401
    response = client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 429
    assert PASSWORD not in response.text


def test_idempotent_intake_and_conflicting_payload(client):
    first = create(client)
    second = create(client)
    assert first["id"] == second["id"]
    assert client.get("/api/overview").json()["TOTAL"] == 1
    assert len(client.get("/api/events").json()["items"]) == 1
    result = client.post(
        "/api/requests",
        json={"external_id": "sample-1", "subject": "Changed", "message": "Invoice"},
    )
    assert result.status_code == 409


def test_human_approval_and_rejection(client):
    row = create(client)
    decision = {
        "expected_version": row["version"],
        "action": "approve",
        "category": "billing",
        "priority": "normal",
        "reason": "Invoice verified",
    }
    response = client.post(f"/api/requests/{row['id']}/decision", json=decision)
    assert response.status_code == 200
    approved = response.json()
    assert approved["state"] == "COMPLETED" and approved["approval_mode"] == "human"
    assert approved["delivery"] and "message" not in approved["delivery"]["payload"]
    assert client.post(f"/api/requests/{row['id']}/decision", json=decision).status_code == 409
    other = create(client, "reject")
    decision.update(action="reject", reason="Duplicate request")
    rejected = client.post(f"/api/requests/{other['id']}/decision", json=decision).json()
    assert rejected["state"] == "REJECTED" and rejected["delivery"] is None


def test_preview_required_and_does_not_create_requests(client):
    assert client.post("/api/policy/activate", json={"expected_version": 0}).status_code == 409
    activate(client)
    assert client.get("/api/overview").json()["TOTAL"] == 0


def test_policy_auto_approval_manual_override_and_pause(client):
    policy = activate(client)
    automatic = create(client)
    assert automatic["state"] == "COMPLETED" and automatic["approval_mode"] == "policy"
    assert automatic["policy_revision"] == policy["active_revision"]
    refund = create(client, "refund", "Invoice refund", "Please refund this invoice.")
    assert refund["state"] == "PENDING_REVIEW" and refund["delivery"] is None
    assert "manual review wins" in refund["events"][-1]["detail"]
    assert (
        client.post("/api/policy/pause", json={"expected_version": policy["version"]}).status_code
        == 200
    )
    assert create(client, "paused")["state"] == "PENDING_REVIEW"


def test_preview_is_bound_to_session_version_and_expiry(app, client):
    client.post(
        "/api/policy/preview",
        json={"expected_version": 0, "sample": {"subject": "Invoice", "message": "Invoice"}},
    )
    with TestClient(app, headers={"Origin": "http://testserver"}) as other:
        other.headers.update(sign_in(other))
        assert other.post("/api/policy/activate", json={"expected_version": 0}).status_code == 409
    saved = client.put(
        "/api/policy", json={"expected_version": 0, "document": Policy().model_dump()}
    )
    assert saved.status_code == 200
    assert client.post("/api/policy/activate", json={"expected_version": 1}).status_code == 409
    app.state.store.preview(
        1, Sample(subject="Invoice", message="Invoice"), "expired-actor", time.time() - 1801
    )
    with pytest.raises(Conflict):
        app.state.store.set_active(1, "expired-actor", time.time(), True)


def test_save_draft_preserves_active_revision(client):
    active = activate(client)
    saved = client.put(
        "/api/policy",
        json={
            "expected_version": active["version"],
            "document": {**Policy().model_dump(), "categories": ["support"]},
        },
    ).json()
    assert saved["draft"]["categories"] == ["support"]
    assert saved["active"]["categories"] == ["billing"]
    assert create(client)["state"] == "COMPLETED"


def test_competing_reviews_create_one_delivery(app, client):
    row = create(client)
    decision = Decision(
        expected_version=0,
        action="approve",
        category="billing",
        priority="normal",
        reason="Verified",
    )

    def run(_):
        try:
            app.state.store.decide(row["id"], decision)
            return "approved"
        except Conflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, range(8)))
    assert results.count("approved") == 1 and results.count("conflict") == 7
    detail = app.state.store.detail(row["id"])
    assert sum(e["kind"] == "DELIVERY_RECORDED" for e in detail["events"]) == 1


def test_failed_delivery_record_rolls_back_decision(app, client):
    row = create(client)
    decision = Decision(
        expected_version=0,
        action="approve",
        category="billing",
        priority="normal",
        reason="Verified",
    )
    with (
        patch.object(
            app.state.store,
            "record_delivery",
            side_effect=RuntimeError("Synthetic storage failure"),
        ),
        pytest.raises(RuntimeError),
    ):
        app.state.store.decide(row["id"], decision)
    detail = app.state.store.detail(row["id"])
    assert detail["state"] == "PENDING_REVIEW" and len(detail["events"]) == 1


def test_validation_limits_and_security_headers(client):
    invalid_password = "sensitive-input-" * 12
    invalid_login = client.post("/api/login", json={"password": invalid_password})
    assert invalid_login.status_code == 422 and invalid_password not in invalid_login.text
    assert (
        client.post(
            "/api/requests", json={"external_id": "empty", "subject": " ", "message": "message"}
        ).status_code
        == 422
    )
    assert client.post("/api/requests", content="x" * 65537).status_code == 413
    assert client.get("/api/requests?limit=101").status_code == 422
    response = client.get("/health")
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
