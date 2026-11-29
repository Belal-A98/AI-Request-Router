"""Shared enforcement and fail-closed protection under store faults."""

import pytest
from sqlalchemy import text

from airr.core.limits import consume_limit
from airr.core.problem import APIProblem


def test_limit_is_enforced_across_separate_callers(app):
    sf = app.state.test_sf
    for _ in range(3):
        consume_limit(sf, app.state.settings.protection_key, "synthetic", "account", 3, 300)
    with pytest.raises(APIProblem) as exc:
        consume_limit(sf, app.state.settings.protection_key, "synthetic", "account", 3, 300)
    assert exc.value.status == 429
    assert int(exc.value.headers["Retry-After"]) > 0


def test_missing_protection_table_stops_intake(client, app):
    with app.state.test_sf.begin() as db:
        db.execute(text("DROP TABLE rate_limit_buckets"))
    response = client.post(
        "/api/v1/requests",
        headers={"X-Source-Key": app.state.settings.source_key},
        json={"external_id": "x", "subject": "Synthetic", "message": "Synthetic"},
    )
    assert response.status_code == 503
