"""Phase 3 tests: additive triage projection and active delivery brief on RequestDetail."""

from dataclasses import replace

from airr.modules.auth.service import create_user
from airr.modules.classification.worker import process_classification_once
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request


def _admin_csrf(client, app, email="phase3-admin@example.invalid"):
    with app.state.test_sf.begin() as db:
        create_user(db, email, "SyntheticPassword!123", "admin")
    login = client.post("/auth/login", json={"email": email, "password": "SyntheticPassword!123"})
    assert login.status_code == 200
    csrf = {"X-CSRF-Token": login.json()["csrf_token"]}
    assert (
        client.post(
            "/auth/reauth", headers=csrf, json={"password": "SyntheticPassword!123"}
        ).status_code
        == 200
    )
    return csrf


def test_triage_list_projection_cursor_scope_and_active_delivery_brief(client, app):
    csrf = _admin_csrf(client, app)
    app.state.settings = replace(
        app.state.settings,
        cursor_key="phase3-triage-cursor-key-0123456789abcdef012345",  # gitleaks:allow -- synthetic test fixture
    )

    sf = app.state.test_sf
    r1 = create_request(
        sf,
        Intake(
            external_id="EXT-TRIAGE-1",
            subject="Billing statement mismatch",
            message="Sensitive customer body that must not appear in triage list",
        ),
        dedupe_key=app.state.settings.dedupe_key,
    )["request_id"]
    r2 = create_request(
        sf,
        Intake(
            external_id="EXT-TRIAGE-2",
            subject="Support login reset",
            message="Another full body excluded from list projections",
        ),
        dedupe_key=app.state.settings.dedupe_key,
    )["request_id"]
    assert process_classification_once(sf, app.state.settings)
    assert process_classification_once(sf, app.state.settings)

    # Metadata-only endpoint remains unchanged (DEC-10).
    plain_list = client.get("/api/v1/requests", params={"limit": 1})
    assert plain_list.status_code == 200
    plain_payload = plain_list.json()
    assert len(plain_payload["items"]) == 1
    assert "subject" not in plain_payload["items"][0]
    assert "message" not in plain_payload["items"][0]
    assert "external_id" not in plain_payload["items"][0]
    assert plain_payload["next_cursor"]

    # Triage endpoint includes subject while omitting body and external_id.
    triage_list = client.get("/api/v1/requests/triage", params={"limit": 1})
    assert triage_list.status_code == 200
    triage_payload = triage_list.json()
    assert len(triage_payload["items"]) == 1
    assert triage_payload["items"][0]["subject"] in {
        "Billing statement mismatch",
        "Support login reset",
    }
    assert "message" not in triage_payload["items"][0]
    assert "external_id" not in triage_payload["items"][0]
    assert triage_payload["next_cursor"]

    # Cursor scopes are isolated across /requests and /requests/triage.
    cross_cursor = client.get(
        "/api/v1/requests/triage",
        params={"limit": 1, "cursor": plain_payload["next_cursor"]},
    )
    assert cross_cursor.status_code == 422
    assert cross_cursor.json()["error"]["code"] == "INVALID_CURSOR"

    # Detail starts with active_delivery=None while PENDING_REVIEW.
    detail_before = client.get(f"/api/v1/requests/{r1}").json()
    assert detail_before["status"] == "PENDING_REVIEW"
    assert detail_before["active_delivery"] is None

    # Approve to create an internal pending delivery and check active_delivery brief.
    approve = client.post(
        f"/api/v1/requests/{r1}/approve",
        headers=csrf,
        json={
            "expected_version": detail_before["version"],
            "category": "billing",
            "priority": "normal",
        },
    )
    assert approve.status_code == 200
    detail_after = client.get(f"/api/v1/requests/{r1}").json()
    assert detail_after["status"] == "APPROVED"
    brief = detail_after["active_delivery"]
    assert brief is not None
    assert brief["status"] == "PENDING"
    assert brief["attempts_total"] == 0
    assert brief["can_cancel"] is True

    # Pre-send cancel via active_delivery clears active_delivery and returns request to PENDING_REVIEW.
    cancelled = client.post(
        f"/api/v1/deliveries/{brief['id']}/cancel",
        headers=csrf,
        json={
            "expected_request_version": detail_after["version"],
            "expected_delivery_version": brief["version"],
            "reason": "Cancel internal dispatch before worker pickup",
        },
    )
    assert cancelled.status_code == 200
    detail_reverted = client.get(f"/api/v1/requests/{r1}").json()
    assert detail_reverted["status"] == "PENDING_REVIEW"
    assert detail_reverted["active_delivery"] is None
    assert r2 != r1
