"""Public extraction boundaries and repeatable local configuration."""

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from airr.modules.auth.service import create_user


def authenticate(client, app):
    with app.state.test_sf.begin() as db:
        create_user(db, "public-admin@example.invalid", "SyntheticPublicAdminPass123!", "admin")
    auth = client.post(
        "/auth/login",
        json={"email": "public-admin@example.invalid", "password": "SyntheticPublicAdminPass123!"},
    )
    headers = {"X-CSRF-Token": auth.json()["csrf_token"]}
    assert (
        client.post(
            "/auth/reauth", headers=headers, json={"password": "SyntheticPublicAdminPass123!"}
        ).status_code
        == 200
    )
    return headers


@pytest.mark.parametrize("kind", ["slack", "teams", "email_smtp"])
def test_deferred_destinations_rejected(client, app, kind):
    headers = authenticate(client, app)
    response = client.post(
        "/api/v1/destinations",
        headers=headers,
        json={
            "name": "Unsupported",
            "connector_type": kind,
            "url": "https://receiver.example.com/hook",
        },
    )
    assert response.status_code == 422


def test_mailbox_fields_and_route_are_not_public(client, app):
    headers = authenticate(client, app)
    base = {"source_id": "public", "name": "Public source"}
    assert (
        client.post(
            "/api/v1/sources", headers=headers, json={**base, "connector_type": "email_imap"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/sources", headers=headers, json={**base, "imap_password": "not-accepted"}
        ).status_code
        == 422
    )
    assert client.post("/api/v1/sources/public/imap-test", headers=headers).status_code == 404
    created = client.post(
        "/api/v1/sources",
        headers=headers,
        json={
            **base,
            "connector_type": "mapped_webhook",
            "field_mapping": {
                "external_id": "ticket.id",
                "subject": "ticket.title",
                "message": "ticket.body",
            },
        },
    )
    assert created.status_code == 201
    assert "imap_config" not in created.json()
    schema = client.get("/openapi.json").json()
    assert not any("imap-test" in path for path in schema["paths"])
    assert "ImapConfigInput" not in schema["components"]["schemas"]


def test_local_configuration_is_independent_and_not_rotated(tmp_path):
    file = Path(__file__).parents[1] / "scripts/bootstrap_local.py"
    spec = importlib.util.spec_from_file_location("public_bootstrap", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with patch.object(module.subprocess, "check_output", return_value="sample-public-revision\n"):
        target = module.prepare(tmp_path, tmp_path / "state")
        first = target.read_bytes()
        module.prepare(tmp_path, tmp_path / "state")
    assert target.read_bytes() == first
    values = dict(
        line.split("=", 1)
        for line in first.decode().splitlines()
        if line and not line.startswith("#")
    )
    keys = [
        values[key]
        for key in [
            "AIRR_SOURCE_KEY",
            "AIRR_REVIEWER_KEY",
            "AIRR_PROTECTION_KEY",
            "AIRR_CURSOR_KEY",
            "AIRR_DEDUPE_KEY",
            "AIRR_WEBHOOK_SECRET",
        ]
    ]
    keys.append(json.loads(values["AIRR_CSRF_KEYS_JSON"])["k1"])
    assert len(keys) == len(set(keys)) and min(map(len, keys)) >= 32
    assert values["AIRR_CLASSIFIER_MODE"] == "rules"
    assert values["AIRR_ENABLE_EXTERNAL_DELIVERY"] == "false"
