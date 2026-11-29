"""BYOK AI configuration encryption, RBAC, reauth, SSRF fencing, and worker tests."""

import socket
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select, update

from airr.core.identifiers import now_utc
from airr.core.secrets import decrypt_secret, encrypt_secret
from airr.modules.audit.models import AuditEvent
from airr.modules.auth.models import BrowserSession
from airr.modules.auth.service import create_user
from airr.modules.classification.models import (
    AIProviderConfig,
    Classification,
    ProviderBudgetBucket,
)
from airr.modules.classification.worker import process_classification_once
from airr.modules.requests.models import Request


def _admin_login_headers(client, app, *, reauth=True):
    with app.state.test_sf.begin() as db:
        create_user(db, "ai-admin@example.invalid", "SyntheticAdminPassword123!", "admin")
    login = client.post(
        "/auth/login",
        json={"email": "ai-admin@example.invalid", "password": "SyntheticAdminPassword123!"},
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


def test_secret_encryption_roundtrip_and_tamper_resistance():
    master = "synthetic-master-protection-key-0123456789"
    token = encrypt_secret("sk-synthetic-secret-1234567890", master, context="ai_provider:test")
    assert token.startswith("v1:")
    assert "sk-synthetic-secret" not in token
    assert (
        decrypt_secret(token, master, context="ai_provider:test")
        == "sk-synthetic-secret-1234567890"
    )

    with pytest.raises(ValueError, match="INVALID_ENCRYPTED_SECRET"):
        decrypt_secret(token, master, context="other:context")
    with pytest.raises(ValueError, match="INVALID_ENCRYPTED_SECRET"):
        decrypt_secret(token, "wrong-master-protection-key-0123456789", context="ai_provider:test")
    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    with pytest.raises(ValueError, match="INVALID_ENCRYPTED_SECRET"):
        decrypt_secret(tampered, master, context="ai_provider:test")


def test_ai_config_rbac_reauth_and_secret_protection(client, app, reviewer_headers):
    assert client.get("/api/v1/system/ai-config", headers=reviewer_headers).status_code == 403
    assert (
        client.put(
            "/api/v1/system/ai-config",
            headers=reviewer_headers,
            json={
                "expected_version": 0,
                "classifier_mode": "rules",
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o-mini",
                "allow_private_endpoint": False,
                "daily_budget_microunits": 0,
                "reservation_microunits": 0,
                "input_cost_microunits": 0,
                "output_cost_microunits": 0,
                "price_reference": "",
                "operator_consent": False,
            },
        ).status_code
        == 403
    )

    no_reauth = _admin_login_headers(client, app, reauth=False)
    with app.state.test_sf.begin() as db:
        db.execute(
            update(BrowserSession).values(reauthenticated_at=now_utc() - timedelta(seconds=301))
        )
    blocked = client.put(
        "/api/v1/system/ai-config",
        headers=no_reauth,
        json={
            "expected_version": 0,
            "classifier_mode": "rules",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "daily_budget_microunits": 0,
            "reservation_microunits": 0,
            "input_cost_microunits": 0,
            "output_cost_microunits": 0,
            "price_reference": "",
            "operator_consent": False,
        },
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "REAUTH_REQUIRED"

    assert (
        client.post(
            "/api/v1/system/ai-config/test",
            headers=no_reauth,
            json={},
        ).status_code
        == 403
    )

    reauth = client.post(
        "/auth/reauth",
        headers=no_reauth,
        json={"password": "SyntheticAdminPassword123!"},
    )
    assert reauth.status_code == 200
    allowed = client.put(
        "/api/v1/system/ai-config",
        headers=no_reauth,
        json={
            "expected_version": 0,
            "classifier_mode": "rules",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "daily_budget_microunits": 0,
            "reservation_microunits": 0,
            "input_cost_microunits": 0,
            "output_cost_microunits": 0,
            "price_reference": "",
            "operator_consent": False,
        },
    )
    assert allowed.status_code == 200


def test_role_permissions_least_privilege_for_ai_config():
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "scripts" / "provision_db_roles.py"
    spec = importlib.util.spec_from_file_location("provision_db_roles", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    perms = mod.PERMISSIONS
    assert "ai_provider_configs" in perms["api"]["SELECT, INSERT, UPDATE"]
    assert "ai_provider_configs" not in perms["api"].get("SELECT, INSERT, UPDATE, DELETE", [])
    assert "ai_provider_configs" in perms["worker"]["SELECT"]
    assert "ai_provider_configs" not in perms["worker"].get("SELECT, UPDATE", [])
    assert all("ai_provider_configs" not in tables for tables in perms["retention"].values())


def test_ai_config_validation_versioning_and_key_retention(client, app):
    headers = _admin_login_headers(client, app)

    # Missing consent for hybrid mode -> 422 CONSENT_REQUIRED
    no_consent = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 0,
            "classifier_mode": "hybrid",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "api_key": "sk-live-secret-not-for-logs",
            "daily_budget_microunits": 100000,
            "reservation_microunits": 20000,
            "input_cost_microunits": 1,
            "output_cost_microunits": 2,
            "price_reference": "openai-2026-tier",
            "operator_consent": False,
        },
    )
    assert no_consent.status_code == 422
    assert no_consent.json()["error"]["code"] == "CONSENT_REQUIRED"

    # Private HTTP URL rejected when allow_private_endpoint=False
    bad_url = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 0,
            "classifier_mode": "rules",
            "base_url": "http://169.254.169.254/latest",
            "model": "local-llama",
            "allow_private_endpoint": False,
            "daily_budget_microunits": 0,
            "reservation_microunits": 0,
            "input_cost_microunits": 0,
            "output_cost_microunits": 0,
            "price_reference": "",
            "operator_consent": False,
        },
    )
    assert bad_url.status_code == 422
    assert bad_url.json()["error"]["code"] == "INVALID_PROVIDER_URL"

    # Valid hybrid save stores encrypted key and never exposes it
    saved = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 0,
            "classifier_mode": "hybrid",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "api_key": "sk-secret-value-never-returned",
            "daily_budget_microunits": 200000,
            "reservation_microunits": 50000,
            "input_cost_microunits": 1,
            "output_cost_microunits": 2,
            "price_reference": "openai-2026",
            "operator_consent": True,
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["source"] == "database"
    assert body["version"] == 1
    assert body["api_key_configured"] is True
    assert "sk-secret-value-never-returned" not in saved.text

    with app.state.test_sf() as db:
        row = db.get(AIProviderConfig, "default")
        assert row.api_key_ciphertext.startswith("v1:")
        assert "sk-secret-value-never-returned" not in row.api_key_ciphertext
        audit = db.scalar(select(AuditEvent).where(AuditEvent.event_type == "AI_CONFIG_UPDATED"))
        assert audit is not None and audit.new_status == "hybrid"

    # Optimistic conflict rejected with 409
    stale = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 0,
            "classifier_mode": "rules",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "daily_budget_microunits": 0,
            "reservation_microunits": 0,
            "input_cost_microunits": 0,
            "output_cost_microunits": 0,
            "price_reference": "",
            "operator_consent": False,
        },
    )
    assert stale.status_code == 409

    # Updating budget without passing api_key preserves stored secret
    updated = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 1,
            "classifier_mode": "hybrid",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "daily_budget_microunits": 500000,
            "reservation_microunits": 50000,
            "input_cost_microunits": 1,
            "output_cost_microunits": 2,
            "price_reference": "local-opt-in",
            "operator_consent": True,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert updated.json()["api_key_configured"] is True

    # Explicit clear_api_key drops ciphertext cleanly in rules mode
    cleared = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 2,
            "classifier_mode": "rules",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "clear_api_key": True,
            "daily_budget_microunits": 0,
            "reservation_microunits": 0,
            "input_cost_microunits": 0,
            "output_cost_microunits": 0,
            "price_reference": "",
            "operator_consent": False,
        },
    )
    assert cleared.status_code == 200
    assert cleared.json()["api_key_configured"] is False


def test_ai_connection_probe_ssrf_guard_and_success(client, app, monkeypatch):
    headers = _admin_login_headers(client, app)

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    )
    ssrf = client.post(
        "/api/v1/system/ai-config/test",
        headers=headers,
        json={
            "base_url": "https://internal.example.com/v1",
            "model": "gpt-4o-mini",
            "api_key": "sk-probe-secret-1234",  # gitleaks:allow -- synthetic test fixture
            "allow_private_endpoint": False,
        },
    )
    assert ssrf.status_code == 200
    assert ssrf.json()["ok"] is False
    assert ssrf.json()["error_code"] == "SSRF_BLOCKED"

    monkeypatch.setattr(
        "airr.modules.classification.config_service.resolved_public_ips",
        lambda url: ("api.openai.com", "8.8.8.8"),
    )
    saved = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 0,
            "classifier_mode": "hybrid",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "api_key": "sk-probe-secret-1234",  # gitleaks:allow -- synthetic test fixture
            "allow_private_endpoint": False,
            "daily_budget_microunits": 100000,
            "reservation_microunits": 20000,
            "input_cost_microunits": 1,
            "output_cost_microunits": 2,
            "price_reference": "synthetic",
            "operator_consent": True,
        },
    )
    assert saved.status_code == 200
    fake_cm = MagicMock()
    fake_resp = MagicMock()
    fake_resp.read.return_value = (
        b'{"choices":[{"message":{"content":"{\\"category\\":\\"billing\\",'
        b'\\"priority\\":\\"high\\",\\"confidence\\":0.95,'
        b'\\"reason\\":\\"Invoice billing test.\\"}"}}],'
        b'"usage":{"prompt_tokens":18,"completion_tokens":12}}'
    )
    fake_cm.__enter__.return_value = fake_resp
    with patch("airr.modules.classification.llm.open_provider", return_value=fake_cm):
        ok = client.post(
            "/api/v1/system/ai-config/test",
            headers=headers,
            json={
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o-mini",
                "api_key": "sk-probe-secret-1234",  # gitleaks:allow -- synthetic test fixture
                "allow_private_endpoint": False,
            },
        )
    assert ok.status_code == 200
    data = ok.json()
    assert data["ok"] is True
    assert data["category"] == "billing"
    assert data["priority"] == "high"
    assert data["prompt_tokens"] == 18
    assert data["completion_tokens"] == 12
    assert "sk-probe-secret-1234" not in ok.text
    with app.state.test_sf() as db:
        bucket = db.scalar(select(ProviderBudgetBucket))
        assert bucket.used_microunits == 20000
        assert bucket.reserved_microunits == 0


def test_worker_uses_db_byok_config_and_updates_status_flag(client, app, source_headers):
    headers = _admin_login_headers(client, app)
    save = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json={
            "expected_version": 0,
            "classifier_mode": "hybrid",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "allow_private_endpoint": False,
            "api_key": "sk-worker-byok-secret-9999",
            "daily_budget_microunits": 100000,
            "reservation_microunits": 20000,
            "input_cost_microunits": 1,
            "output_cost_microunits": 2,
            "price_reference": "openai-tier",
            "operator_consent": True,
        },
    )
    assert save.status_code == 200

    status = client.get("/api/v1/system/status", headers=headers)
    assert status.status_code == 200
    assert status.json()["flags"]["llm_enabled"] is True

    rid = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={"external_id": "byok-1", "subject": "Quote", "message": "Need pricing"},
    ).json()["request_id"]

    fake_cm = MagicMock()
    fake_resp = MagicMock()
    fake_resp.read.return_value = (
        b'{"choices":[{"message":{"content":"{\\"category\\":\\"sales\\",'
        b'\\"priority\\":\\"normal\\",\\"confidence\\":0.92,'
        b'\\"reason\\":\\"Commercial sales pricing inquiry.\\"}"}}],'
        b'"usage":{"prompt_tokens":50,"completion_tokens":20}}'
    )
    fake_cm.__enter__.return_value = fake_resp
    with patch("airr.modules.classification.llm.open_provider", return_value=fake_cm) as mocked:
        assert process_classification_once(app.state.test_sf, app.state.settings)
        sent_req = mocked.call_args.args[0]
        assert sent_req.headers["Authorization"] == "Bearer sk-worker-byok-secret-9999"

    with app.state.test_sf() as db:
        req = db.get(Request, rid)
        assert req.status == "PENDING_REVIEW"
        assert req.category == "sales"
        assert req.classifier_mode == "hybrid"
        cls_row = db.scalar(select(Classification).where(Classification.request_id == rid))
        assert cls_row.provider_mode == "llm"
        bucket = db.scalar(select(ProviderBudgetBucket))
        assert bucket.used_microunits == 50 * 1 + 20 * 2
        assert bucket.reserved_microunits == 0

    cfg_after = client.get("/api/v1/system/ai-config", headers=headers).json()
    assert cfg_after["budget_today"]["used_microunits"] == 90
    assert cfg_after["budget_today"]["limit_microunits"] == 100000
