"""Dynamic routing category management, worker/LLM dynamic validation, and RBAC tests."""

import importlib.util
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select, update

from airr.core.identifiers import now_utc
from airr.modules.audit.models import AuditEvent
from airr.modules.auth.models import BrowserSession
from airr.modules.auth.service import create_user
from airr.modules.classification.llm import LLMClassifier, build_prompt
from airr.modules.classification.models import Classification, RoutingCategory
from airr.modules.classification.rules import DEFAULT_CATEGORY_SEEDS, classify
from airr.modules.classification.worker import process_classification_once
from airr.modules.requests.models import Request


def _load_permissions() -> dict:
    path = Path(__file__).resolve().parents[1] / "scripts" / "provision_db_roles.py"
    spec = importlib.util.spec_from_file_location("provision_db_roles", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.PERMISSIONS


def _admin_login_headers(client, app, *, reauth=True):
    with app.state.test_sf.begin() as db:
        create_user(db, "cat-admin@example.invalid", "SyntheticAdminPassword123!", "admin")
    login = client.post(
        "/auth/login",
        json={"email": "cat-admin@example.invalid", "password": "SyntheticAdminPassword123!"},
    )
    assert login.status_code == 200
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}
    if reauth:
        r = client.post(
            "/auth/reauth",
            headers=headers,
            json={"password": "SyntheticAdminPassword123!"},
        )
        assert r.status_code == 200
    return headers


def _create_destination(client, headers, name="Shipping Hub"):
    resp = client.post(
        "/api/v1/destinations",
        headers=headers,
        json={
            "name": name,
            "url": "https://shipping.example.com/webhook",
            "payload_policy": "metadata_only",
            "shared_fields": {},
        },
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_categories_list_seeds_defaults_and_enforces_rbac_reauth(client, app, reviewer_headers):
    listed = client.get("/api/v1/categories", headers=reviewer_headers)
    assert listed.status_code == 200
    ids = [item["id"] for item in listed.json()["items"]]
    assert ids == ["billing", "support", "sales", "other"]

    options = client.get("/api/v1/review-options", headers=reviewer_headers)
    assert options.status_code == 200
    assert [c["id"] for c in options.json()["categories"]] == [
        "billing",
        "support",
        "sales",
        "other",
    ]

    # Reviewer cannot mutate categories
    forbidden_create = client.post(
        "/api/v1/categories",
        headers=reviewer_headers,
        json={
            "id": "shipping",
            "name_en": "Shipping",
            "name_ar": "Shipping AR",
            "keywords": ["parcel"],
        },
    )
    assert forbidden_create.status_code == 403

    forbidden_update = client.put(
        "/api/v1/categories/billing",
        headers=reviewer_headers,
        json={
            "expected_version": 1,
            "name_en": "Billing",
            "name_ar": "Billing AR",
            "keywords": ["invoice"],
        },
    )
    assert forbidden_update.status_code == 403

    # Admin without fresh reauth is rejected with REAUTH_REQUIRED
    stale_headers = _admin_login_headers(client, app, reauth=False)
    with app.state.test_sf.begin() as db:
        db.execute(
            update(BrowserSession).values(reauthenticated_at=now_utc() - timedelta(seconds=301))
        )
    blocked = client.post(
        "/api/v1/categories",
        headers=stale_headers,
        json={
            "id": "shipping",
            "name_en": "Shipping",
            "name_ar": "Shipping AR",
            "keywords": ["parcel"],
        },
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "REAUTH_REQUIRED"


def test_create_update_category_validation_conflict_and_fallback_guard(client, app):
    headers = _admin_login_headers(client, app)
    dest_id = _create_destination(client, headers)

    created = client.post(
        "/api/v1/categories",
        headers=headers,
        json={
            "id": "shipping",
            "name_en": "Shipping",
            "name_ar": "Shipping AR",
            "keywords": ["Parcel", "parcel", "customs", ""],
            "prompt_instruction": "freight, parcel tracking, and customs clearance",
            "default_priority": "high",
            "default_destination_id": dest_id,
            "enabled": True,
            "display_order": 15,
        },
    )
    assert created.status_code == 201
    data = created.json()
    assert data["id"] == "shipping"
    assert data["keywords"] == ["Parcel", "customs"]
    assert data["default_priority"] == "high"
    assert data["default_destination_id"] == dest_id
    assert data["version"] == 1

    duplicate = client.post(
        "/api/v1/categories",
        headers=headers,
        json={"id": "shipping", "name_en": "Shipping 2", "name_ar": "Shipping 2 AR"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "ALREADY_EXISTS"

    bad_dest = client.post(
        "/api/v1/categories",
        headers=headers,
        json={
            "id": "warranty",
            "name_en": "Warranty",
            "name_ar": "Warranty AR",
            "default_destination_id": "non-existent-destination-id",
        },
    )
    assert bad_dest.status_code == 422
    assert bad_dest.json()["error"]["code"] == "INVALID_DESTINATION"

    stale = client.put(
        "/api/v1/categories/shipping",
        headers=headers,
        json={
            "expected_version": 99,
            "name_en": "Shipping",
            "name_ar": "Shipping AR",
            "keywords": ["parcel"],
        },
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"

    disable_other = client.put(
        "/api/v1/categories/other",
        headers=headers,
        json={
            "expected_version": 1,
            "name_en": "Other",
            "name_ar": "Other AR",
            "keywords": [],
            "enabled": False,
        },
    )
    assert disable_other.status_code == 422
    assert disable_other.json()["error"]["code"] == "FALLBACK_REQUIRED"

    updated = client.put(
        "/api/v1/categories/shipping",
        headers=headers,
        json={
            "expected_version": 1,
            "name_en": "Global Shipping",
            "name_ar": "Global Shipping AR",
            "keywords": ["freight", "tracking"],
            "prompt_instruction": "Updated freight and tracking guidance",
            "default_priority": "normal",
            "default_destination_id": None,
            "enabled": True,
            "display_order": 5,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert updated.json()["name_en"] == "Global Shipping"
    assert updated.json()["default_destination_id"] is None

    with app.state.test_sf() as db:
        row = db.get(RoutingCategory, "shipping")
        assert row is not None
        assert row.version == 2
        events = db.scalars(
            select(AuditEvent.event_type).where(
                AuditEvent.event_type.in_(["CATEGORY_CREATED", "CATEGORY_UPDATED"])
            )
        ).all()
        assert set(events) == {"CATEGORY_CREATED", "CATEGORY_UPDATED"}


def test_dynamic_category_in_worker_rules_and_llm_and_filter_and_approval(
    client, app, source_headers
):
    headers = _admin_login_headers(client, app)
    dest_id = _create_destination(client, headers, name="Logistics Endpoint")

    assert (
        client.post(
            "/api/v1/categories",
            headers=headers,
            json={
                "id": "shipping",
                "name_en": "Shipping",
                "name_ar": "Shipping AR",
                "keywords": ["parcel", "customs"],
                "prompt_instruction": "parcel delivery, customs, and freight shipping",
                "default_priority": "high",
                "default_destination_id": dest_id,
                "enabled": True,
                "display_order": 12,
            },
        ).status_code
        == 201
    )

    # Rules classifier picks custom category from DB without restarts
    rid = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={
            "external_id": "cat-ship-1",
            "subject": "Customs clearance",
            "message": "Please check my parcel delay at border.",
        },
    ).json()["request_id"]
    assert process_classification_once(app.state.test_sf, app.state.settings)

    detail = client.get(f"/api/v1/requests/{rid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["category"] == "shipping"
    assert detail.json()["priority"] == "high"

    # Filtering accepts dynamic category and preserves 422 on unknown category
    filtered = client.get("/api/v1/requests", params={"category": "shipping"}, headers=headers)
    assert filtered.status_code == 200
    assert [item["request_id"] for item in filtered.json()["items"]] == [rid]

    unknown = client.get("/api/v1/requests", params={"category": "nonexistent"}, headers=headers)
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "INVALID_INPUT"
    assert unknown.json()["trace_id"] == unknown.headers["X-Trace-Id"]

    # Prompt studio builds dynamic instructions and validates active DB categories
    cats = list(DEFAULT_CATEGORY_SEEDS) + [
        {
            "id": "shipping",
            "name_en": "Shipping",
            "name_ar": "Shipping AR",
            "keywords": ["parcel"],
            "prompt_instruction": "parcel delivery, customs, and freight shipping",
            "default_priority": "high",
            "enabled": True,
        }
    ]
    prompt = build_prompt("Need freight status", "Any parcel updates?", categories=cats)
    import json

    context = json.loads(prompt.split("\n", 1)[1])
    assert {
        "id": "shipping",
        "description": "parcel delivery, customs, and freight shipping",
    } in context["categories"]

    llm = LLMClassifier(
        base_url="https://api.openai.com/v1",
        api_key="sk-synthetic-test",
        model="gpt-4o-mini",
    )
    fake_cm = MagicMock()
    fake_resp = MagicMock()
    fake_resp.read.return_value = (
        b'{"choices":[{"message":{"content":"{\\"category\\":\\"shipping\\",'
        b'\\"priority\\":\\"high\\",\\"confidence\\":0.94,'
        b'\\"reason\\":\\"Freight customs question.\\"}"}}],'
        b'"usage":{"prompt_tokens":15,"completion_tokens":10}}'
    )
    fake_cm.__enter__.return_value = fake_resp
    with patch("airr.modules.classification.llm.open_provider", return_value=fake_cm):
        out = llm.classify("Freight", "Customs hold", categories=cats)
    assert out.category == "shipping"
    assert out.priority == "high"
    assert out.mode == "llm"

    bad_resp = MagicMock()
    bad_resp.read.return_value = (
        b'{"choices":[{"message":{"content":"{\\"category\\":\\"ghost\\",'
        b'\\"priority\\":\\"normal\\",\\"confidence\\":0.5,'
        b'\\"reason\\":\\"Hallucinated category.\\"}"}}]}'
    )
    bad_cm = MagicMock()
    bad_cm.__enter__.return_value = bad_resp
    with (
        patch("airr.modules.classification.llm.open_provider", return_value=bad_cm),
        pytest.raises(ValueError, match="outside allowed enum"),
    ):
        llm.classify("Freight", "Unknown", categories=cats)

    # Disabling category rejects new approvals targeting it while keeping historical filter working
    approve_ok = client.post(
        f"/api/v1/requests/{rid}/approve",
        headers=headers,
        json={"expected_version": 1, "category": "shipping", "priority": "high"},
    )
    assert approve_ok.status_code == 200
    assert approve_ok.json()["status"] == "APPROVED"

    assert (
        client.put(
            "/api/v1/categories/shipping",
            headers=headers,
            json={
                "expected_version": 1,
                "name_en": "Shipping",
                "name_ar": "Shipping AR",
                "keywords": ["parcel"],
                "enabled": False,
            },
        ).status_code
        == 200
    )
    opts_after = client.get("/api/v1/review-options", headers=headers).json()
    assert "shipping" not in [c["id"] for c in opts_after["categories"]]

    rid2 = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={"external_id": "cat-ship-2", "subject": "Other topic", "message": "Hello team"},
    ).json()["request_id"]
    assert process_classification_once(app.state.test_sf, app.state.settings)

    with app.state.test_sf() as db:
        cls_row = db.scalar(select(Classification).where(Classification.request_id == rid2))
        assert cls_row.proposed_category == "other"

    reject_disabled = client.post(
        f"/api/v1/requests/{rid2}/approve",
        headers=headers,
        json={"expected_version": 1, "category": "shipping", "priority": "normal"},
    )
    assert reject_disabled.status_code == 422
    assert reject_disabled.json()["error"]["code"] == "INVALID_INPUT"

    historical = client.get("/api/v1/requests", params={"category": "shipping"}, headers=headers)
    assert historical.status_code == 200
    assert len(historical.json()["items"]) == 1

    # Rules classify still works smoothly with default seeds
    default_rule = classify("General greeting", "No matching terms")
    assert default_rule.category == "other"
    assert isinstance(Request.__tablename__, str)


def test_provision_db_roles_grants_routing_categories():
    permissions = _load_permissions()
    assert "routing_categories" in permissions["api"]["SELECT, INSERT, UPDATE"]
    assert "routing_categories" in permissions["worker"]["SELECT"]
