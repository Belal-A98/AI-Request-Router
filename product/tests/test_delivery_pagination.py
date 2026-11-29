"""Delivery journal navigation must advance instead of repeating the same records."""

from airr.modules.auth.service import create_user
from airr.modules.classification.worker import process_classification_once
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request
from airr.modules.reviews.schemas import Approval
from airr.modules.reviews.service import approve_request


def test_delivery_pages_advance_and_reject_invalid_boundaries(client, app):
    sf = app.state.test_sf
    with sf.begin() as db:
        user = create_user(
            db, "journal-admin@example.invalid", "SyntheticJournalPassword!123", "admin"
        )
        actor = user.id
    for index in range(3):
        accepted = create_request(
            sf,
            Intake(external_id=f"journal-{index}", subject="Invoice", message="Synthetic"),
            dedupe_key=app.state.settings.dedupe_key,
        )
        assert process_classification_once(sf)
        approve_request(
            sf,
            accepted["request_id"],
            Approval(expected_version=1, category="billing", priority="normal"),
            actor_id=actor,
        )
    signed_in = client.post(
        "/auth/login",
        json={"email": "journal-admin@example.invalid", "password": "SyntheticJournalPassword!123"},
    )
    assert signed_in.status_code == 200
    first = client.get("/api/v1/deliveries?limit=1&offset=0&status=PENDING")
    second = client.get("/api/v1/deliveries?limit=1&offset=1&status=PENDING")
    assert first.status_code == second.status_code == 200
    assert len(first.json()["items"]) == len(second.json()["items"]) == 1
    assert first.json()["items"][0]["id"] != second.json()["items"][0]["id"]
    assert client.get("/api/v1/deliveries?limit=1&offset=3").json()["items"] == []
    assert client.get("/api/v1/deliveries?limit=0").status_code == 422
    assert client.get("/api/v1/deliveries?offset=-1").status_code == 422
