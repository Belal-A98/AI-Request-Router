"""Intake atomic duplicates and safe cursor/list contracts."""

from sqlalchemy import func, select

from airr.modules.requests.models import IdempotencyKey
from airr.modules.requests.queries import list_requests
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request


def test_duplicate_external_identifier_binds_a_new_optional_key(app):
    sf = app.state.test_sf
    payload = Intake(external_id="duplicate", subject="Synthetic", message="Synthetic")
    first = create_request(sf, payload, dedupe_key=app.state.settings.dedupe_key)
    second = create_request(
        sf,
        payload,
        idempotency_key="new-key-for-existing-request",
        dedupe_key=app.state.settings.dedupe_key,
    )
    assert first["request_id"] == second["request_id"] and second["duplicate"]
    with sf() as db:
        assert db.scalar(select(func.count(IdempotencyKey.request_id))) == 1


def test_cursor_is_bound_to_filters_and_list_never_returns_text(app):
    sf = app.state.test_sf
    for i in range(3):
        create_request(
            sf,
            Intake(external_id=f"page-{i}", subject="Private", message="Private"),
            dedupe_key=app.state.settings.dedupe_key,
        )
    first = list_requests(
        sf, limit=1, cursor_key=app.state.settings.cursor_key, principal_id="reviewer"
    )
    assert not {"subject", "message", "external_id"} & first["items"][0].keys()
    assert first["next_cursor"]
    second = list_requests(
        sf,
        limit=1,
        cursor=first["next_cursor"],
        cursor_key=app.state.settings.cursor_key,
        principal_id="reviewer",
    )
    assert first["items"][0]["id"] != second["items"][0]["id"]
    import pytest

    from airr.core.problem import APIProblem

    with pytest.raises(APIProblem):
        list_requests(
            sf,
            limit=1,
            cursor=first["next_cursor"],
            q="changed",
            cursor_key=app.state.settings.cursor_key,
            principal_id="reviewer",
        )
