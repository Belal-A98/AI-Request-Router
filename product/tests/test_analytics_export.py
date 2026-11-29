"""Analytics overview breakdown, AI agreement metrics, and formula-safe CSV export tests."""

import csv
import io

from airr.modules.classification.worker import process_classification_once
from airr.modules.requests.queries import csv_safe_cell


def test_csv_formula_injection_neutralization():
    assert csv_safe_cell("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    assert csv_safe_cell("+1+2") == "'+1+2"
    assert csv_safe_cell("-SUM(A1:A2)") == "'-SUM(A1:A2)"
    assert csv_safe_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert csv_safe_cell("\t=1+1") == "'\t=1+1"
    assert csv_safe_cell("  =HYPERLINK()") == "'  =HYPERLINK()"
    assert csv_safe_cell("line1\nline2") == "line1 line2"
    assert csv_safe_cell("safe-id-123") == "safe-id-123"
    assert csv_safe_cell(None) == ""


def test_overview_analytics_and_agreement_metrics(client, app, source_headers, reviewer_headers):
    r1 = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={"external_id": "an-1", "subject": "Invoice copy", "message": "Please send invoice"},
    ).json()["request_id"]
    r2 = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={"external_id": "an-2", "subject": "Pricing", "message": "Need quote today urgent"},
    ).json()["request_id"]
    assert process_classification_once(app.state.test_sf, app.state.settings)
    assert process_classification_once(app.state.test_sf, app.state.settings)

    # Approve r1 keeping AI category ('billing'); override r2 from 'sales' to 'support'
    assert (
        client.post(
            f"/api/v1/requests/{r1}/approve",
            headers=reviewer_headers,
            json={"expected_version": 1, "category": "billing", "priority": "normal"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/requests/{r2}/approve",
            headers=reviewer_headers,
            json={"expected_version": 1, "category": "support", "priority": "high"},
        ).status_code
        == 200
    )

    ov = client.get("/api/v1/overview", headers=reviewer_headers)
    assert ov.status_code == 200
    data = ov.json()
    assert data["total"] == 2
    assert data["counts_by_status"]["approved"] == 2
    assert data["counts_by_category"] == {"billing": 1, "support": 1}
    assert data["counts_by_priority"] == {"normal": 1, "high": 1}
    assert len(data["daily_volume"]) == 14
    assert sum(point["total"] for point in data["daily_volume"]) == 2
    assert all(point["total"] == 0 for point in data["daily_volume"][:-1])
    assert data["daily_volume"][-1]["total"] == 2
    assert data["daily_volume"][-1]["completed"] == 0
    assert data["ai_agreement_rate"] is None  # Both proposals used deterministic rules.
    assert isinstance(data["avg_review_seconds"], float)
    assert data["avg_review_seconds"] >= 0.0


def test_csv_export_requires_authentication(client, source_headers):
    assert client.get("/api/v1/requests/export").status_code == 401
    assert client.get("/api/v1/requests/export", headers=source_headers).status_code == 401


def test_requests_csv_export_auth_filtering_and_sanitization(
    client, app, source_headers, reviewer_headers
):
    assert (
        client.post(
            "/api/v1/requests",
            headers=source_headers,
            json={
                "external_id": "=2+5",
                "subject": "Invoice needed",
                "message": "Confidential customer narrative that should stay out of CSV.",
            },
        ).status_code
        == 202
    )
    assert (
        client.post(
            "/api/v1/requests",
            headers=source_headers,
            json={
                "external_id": "norm-100",
                "subject": "Support bug",
                "message": "Broken login button",
            },
        ).status_code
        == 202
    )
    assert process_classification_once(app.state.test_sf, app.state.settings)
    assert process_classification_once(app.state.test_sf, app.state.settings)

    bad_filter = client.get(
        "/api/v1/requests/export",
        params={"category": "nonexistent"},
        headers=reviewer_headers,
    )
    assert bad_filter.status_code == 422

    res = client.get(
        "/api/v1/requests/export",
        params={"category": "billing"},
        headers=reviewer_headers,
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="airr-requests.csv"' in res.headers["content-disposition"]
    assert res.headers["cache-control"] == "no-store"
    assert "Confidential customer narrative" not in res.text

    rows = list(csv.reader(io.StringIO(res.text)))
    assert rows[0] == [
        "request_id",
        "external_id",
        "source_id",
        "status",
        "category",
        "priority",
        "classifier_mode",
        "created_at",
        "approved_at",
    ]
    assert len(rows) == 2
    assert rows[1][1] == "'=2+5"
    assert rows[1][4] == "billing"
