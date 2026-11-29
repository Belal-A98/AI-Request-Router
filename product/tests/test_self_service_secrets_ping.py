"""Self-service source webhook secrets, destination security/host approval, and ping probe tests."""

import hashlib
import hmac
import json
import secrets
import socket
import time
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from sqlalchemy import func, select, update

from airr.core.identifiers import now_utc
from airr.core.secrets import decrypt_secret
from airr.modules.audit.models import AuditEvent
from airr.modules.auth.models import BrowserSession
from airr.modules.auth.service import create_user
from airr.modules.classification.worker import process_classification_once
from airr.modules.delivery.models import Delivery
from airr.modules.delivery.worker import process_delivery_once
from airr.modules.destinations.models import Destination
from airr.modules.requests.models import Request
from airr.modules.sources.models import Source


def _admin_login_headers(client, app, *, email="sec-admin@example.invalid", reauth=True):
    with app.state.test_sf.begin() as db:
        create_user(db, email, "SyntheticAdminPassword123!", "admin")
    login = client.post(
        "/auth/login",
        json={"email": email, "password": "SyntheticAdminPassword123!"},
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


def _signed_webhook(payload_dict: dict, secret: str, *, timestamp: int | None = None):
    raw = json.dumps(payload_dict, separators=(",", ":")).encode("utf-8")
    ts = str(int(time.time()) if timestamp is None else timestamp)
    nonce = secrets.token_urlsafe(24)
    sig = hmac.new(
        secret.encode("utf-8"),
        ts.encode("ascii") + b"." + nonce.encode("ascii") + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    return raw, {
        "Content-Type": "application/json",
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": "sha256=" + sig,
    }


def test_source_webhook_secret_rotation_clear_and_auth_precedence(client, app, reviewer_headers):
    assert (
        client.post(
            "/api/v1/sources/default/webhook-secret",
            headers=reviewer_headers,
            json={"expected_version": 0},
        ).status_code
        == 403
    )

    admin_headers = _admin_login_headers(client, app)
    created = client.post(
        "/api/v1/sources",
        headers=admin_headers,
        json={"source_id": "shopify_store", "name": "Shopify Store"},
    )
    assert created.status_code == 201
    assert created.json()["webhook_secret_configured"] is False

    # Stale reauth is blocked
    with app.state.test_sf.begin() as db:
        db.execute(
            update(BrowserSession).values(reauthenticated_at=now_utc() - timedelta(seconds=301))
        )
    blocked = client.post(
        "/api/v1/sources/shopify_store/webhook-secret",
        headers=admin_headers,
        json={"expected_version": 0},
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "REAUTH_REQUIRED"

    assert (
        client.post(
            "/auth/reauth",
            headers=admin_headers,
            json={"password": "SyntheticAdminPassword123!"},
        ).status_code
        == 200
    )

    # Stale expected_version returns 409 VERSION_CONFLICT
    conflict = client.post(
        "/api/v1/sources/shopify_store/webhook-secret",
        headers=admin_headers,
        json={"expected_version": 99},
    )
    assert conflict.status_code == 409

    # Configure fallback env secret too so we prove DB secret takes precedence when set
    env_fallback_secret = "env-fallback-webhook-secret-0123456789abcdef"
    app.state.settings = replace(
        app.state.settings,
        webhook_source_keys={
            **app.state.settings.webhook_source_keys,
            "shopify_store": env_fallback_secret,
        },
    )

    rotated = client.post(
        "/api/v1/sources/shopify_store/webhook-secret",
        headers=admin_headers,
        json={"expected_version": 0},
    )
    assert rotated.status_code == 200
    data = rotated.json()
    wh_secret = data["webhook_secret"]
    assert wh_secret.startswith("airr_whsec_")
    assert len(wh_secret) >= 40
    assert data["webhook_secret_configured"] is True
    assert data["webhook_key_id"].startswith("whk_")
    assert data["version"] == 1

    # Listing does not expose raw or encrypted secret
    listed = client.get("/api/v1/sources", headers=admin_headers)
    assert listed.status_code == 200
    assert wh_secret not in listed.text
    row_view = next(s for s in listed.json()["items"] if s["id"] == "shopify_store")
    assert row_view["webhook_secret_configured"] is True
    assert row_view["webhook_key_id"] == data["webhook_key_id"]

    # Stored secret is encrypted with context binding
    with app.state.test_sf() as db:
        src = db.get(Source, "shopify_store")
        assert src.webhook_secret_encrypted is not None
        assert wh_secret not in src.webhook_secret_encrypted
        assert (
            decrypt_secret(
                src.webhook_secret_encrypted,
                app.state.settings.protection_key,
                context="source_webhook:shopify_store",
            )
            == wh_secret
        )

    # Webhook signed with DB secret succeeds; env fallback rejected while DB secret active
    body = {"external_id": "wh-db-1", "subject": "Order parcel", "message": "Help tracking order"}
    raw_ok, hdr_ok = _signed_webhook(body, wh_secret)
    assert (
        client.post("/api/v1/webhooks/shopify_store", content=raw_ok, headers=hdr_ok).status_code
        == 202
    )

    raw_old, hdr_old = _signed_webhook({**body, "external_id": "wh-old-1"}, env_fallback_secret)
    assert (
        client.post("/api/v1/webhooks/shopify_store", content=raw_old, headers=hdr_old).status_code
        == 401
    )

    # Disabling source enforces 403 SOURCE_DISABLED only after valid HMAC verification
    assert (
        client.post(
            "/api/v1/sources/shopify_store/disable",
            headers=admin_headers,
            json={"expected_version": 1},
        ).status_code
        == 200
    )
    raw_dis, hdr_dis = _signed_webhook({**body, "external_id": "wh-dis-1"}, wh_secret)
    assert (
        client.post("/api/v1/webhooks/shopify_store", content=raw_dis, headers=hdr_dis).status_code
        == 403
    )

    assert (
        client.post(
            "/api/v1/sources/shopify_store/enable",
            headers=admin_headers,
            json={"expected_version": 2},
        ).status_code
        == 200
    )

    # Clearing DB webhook secret restores env fallback cleanly
    cleared = client.post(
        "/api/v1/sources/shopify_store/webhook-secret/clear",
        headers=admin_headers,
        json={"expected_version": 3},
    )
    assert cleared.status_code == 200
    assert cleared.json()["webhook_secret_configured"] is False
    assert cleared.json()["version"] == 4

    raw_fb, hdr_fb = _signed_webhook({**body, "external_id": "wh-fb-1"}, env_fallback_secret)
    assert (
        client.post("/api/v1/webhooks/shopify_store", content=raw_fb, headers=hdr_fb).status_code
        == 202
    )


def test_destination_db_security_revision_immutability_and_delivery_worker(
    client, app, source_headers, monkeypatch
):
    headers = _admin_login_headers(client, app, email="dest-admin@example.invalid")

    # Reject short signing secret
    bad_create = client.post(
        "/api/v1/destinations",
        headers=headers,
        json={
            "name": "Bad Secret Partner",
            "url": "https://partner.example.com/hook",
            "signing_secret": "too-short",
        },
    )
    assert bad_create.status_code == 422

    first_secret = (
        "synthetic-partner-secret-v1-0123456789abcdef"  # gitleaks:allow -- synthetic test fixture
    )
    created = client.post(
        "/api/v1/destinations",
        headers=headers,
        json={
            "name": "Partner Webhook",
            "url": "https://partner.example.com/hook",
            "secret_ref": "partner_k1",
            "signing_secret": first_secret,
            "host_approved": False,
        },
    )
    assert created.status_code == 201
    dest_id = created.json()["id"]
    assert created.json()["signing_configured"] is True
    assert created.json()["host_approved"] is False
    assert created.json()["revision"] == 1
    assert first_secret not in created.text

    assert (
        client.post(
            f"/api/v1/destinations/{dest_id}/enable",
            headers=headers,
            json={"expected_version": 0},
        ).status_code
        == 200
    )

    # External approval onto an unapproved-host destination is rejected upfront (409 DESTINATION_NOT_READY)
    app.state.settings = replace(
        app.state.settings,
        enable_external_delivery=True,
        allowed_destination_hosts=(),
        destination_secrets={"placeholder": "placeholder-env-secret-0123456789abcdef"},
    )
    opts = client.get("/api/v1/review-options", headers=headers).json()["destinations"]
    target_opt = next(d for d in opts if d["id"] == dest_id)
    assert target_opt["ready"] is False
    assert "DESTINATION_HOST_NOT_APPROVED" in target_opt["blocking_reasons"]
    assert "partner.example.com" not in str(opts)

    rid1 = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={"external_id": "dest-sec-1", "subject": "Invoice", "message": "Send receipt"},
    ).json()["request_id"]
    assert process_classification_once(app.state.test_sf, app.state.settings)
    blocked_approve = client.post(
        f"/api/v1/requests/{rid1}/approve",
        headers=headers,
        json={
            "expected_version": 1,
            "category": "billing",
            "priority": "normal",
            "destination_id": dest_id,
            "destination_revision": 1,
        },
    )
    assert blocked_approve.status_code == 409
    assert blocked_approve.json()["error"]["code"] == "DESTINATION_NOT_READY"
    with app.state.test_sf() as db:
        assert db.get(Request, rid1).status == "PENDING_REVIEW"
        assert db.scalar(select(Delivery).where(Delivery.request_id == rid1)) is None

    # Because no unsendable delivery was created, admin can immediately approve host & rotate key to rev 2
    second_secret = (
        "synthetic-partner-secret-v2-fedcba9876543210"  # gitleaks:allow -- synthetic test fixture
    )
    sec_update = client.put(
        f"/api/v1/destinations/{dest_id}/security",
        headers=headers,
        json={
            "expected_version": 1,
            "secret_ref": "partner_k2",
            "signing_secret": second_secret,
            "clear_signing_secret": False,
            "host_approved": True,
        },
    )
    assert sec_update.status_code == 200
    assert sec_update.json()["revision"] == 2
    assert sec_update.json()["version"] == 2
    assert sec_update.json()["host_approved"] is True
    assert sec_update.json()["ready"] is True
    assert sec_update.json()["signing_key_id"] == "partner_k2"
    assert second_secret not in sec_update.text

    # Re-create an active PENDING delivery at rev 2, confirm DESTINATION_IN_USE, then complete cleanly
    assert (
        client.post(
            f"/api/v1/requests/{rid1}/approve",
            headers=headers,
            json={
                "expected_version": 1,
                "category": "billing",
                "priority": "normal",
                "destination_id": dest_id,
                "destination_revision": 2,
            },
        ).status_code
        == 200
    )
    in_use = client.put(
        f"/api/v1/destinations/{dest_id}/security",
        headers=headers,
        json={
            "expected_version": 2,
            "secret_ref": "partner_k2",
            "signing_secret": second_secret,
            "clear_signing_secret": False,
            "host_approved": True,
        },
    )
    assert in_use.status_code == 409
    assert in_use.json()["error"]["code"] == "DESTINATION_IN_USE"
    assert process_delivery_once(app.state.test_sf, sender=lambda *args: 202)
    with app.state.test_sf() as db:
        deliv1_after = db.scalar(select(Delivery).where(Delivery.request_id == rid1))
        assert deliv1_after.status == "SENT"
        assert deliv1_after.destination_revision == 2

    # New approval at revision 2 sends cleanly using DB signing secret & approved DB host
    rid2 = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json={"external_id": "dest-sec-2", "subject": "Invoice 2", "message": "Send receipt 2"},
    ).json()["request_id"]
    assert process_classification_once(app.state.test_sf, app.state.settings)
    assert (
        client.post(
            f"/api/v1/requests/{rid2}/approve",
            headers=headers,
            json={
                "expected_version": 1,
                "category": "billing",
                "priority": "normal",
                "destination_id": dest_id,
                "destination_revision": 2,
            },
        ).status_code
        == 200
    )

    captured_calls = []

    def fake_send(destination, delivery_id, body, secret):
        captured_calls.append((destination.id, destination.secret_ref, secret))
        return 202

    # Defer earlier delivery if present so worker claims rid2's delivery
    with app.state.test_sf.begin() as db:
        d1 = db.scalar(select(Delivery).where(Delivery.request_id == rid1))
        if d1 is not None:
            d1.next_attempt_at = now_utc() + timedelta(hours=1)

    with patch("airr.modules.delivery.worker.send_signed_webhook", side_effect=fake_send):
        # Invoke worker directly with sender=None so it executes full host+secret resolution path
        assert process_delivery_once(app.state.test_sf, sender=None, settings=app.state.settings)

    assert captured_calls == [(dest_id, "partner_k2", second_secret)]


def test_destination_ping_enforces_ssrf_reauth_and_preserves_revision(
    client, app, reviewer_headers, monkeypatch
):
    headers = _admin_login_headers(client, app, email="ping-admin@example.invalid")
    signing_secret = (
        "synthetic-ping-signing-secret-0123456789abcd"  # gitleaks:allow -- synthetic test fixture
    )
    created = client.post(
        "/api/v1/destinations",
        headers=headers,
        json={
            "name": "Ping Target",
            "url": "https://ping-target.example.com/webhook",
            "secret_ref": "ping_k1",
            "signing_secret": signing_secret,
            "host_approved": True,
        },
    )
    assert created.status_code == 201
    dest_id = created.json()["id"]

    # Reviewer cannot ping
    assert (
        client.post(f"/api/v1/destinations/{dest_id}/ping", headers=reviewer_headers).status_code
        == 403
    )

    # SSRF private IP blocked safely
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    )
    ssrf_resp = client.post(f"/api/v1/destinations/{dest_id}/ping", headers=headers)
    assert ssrf_resp.status_code == 200
    assert ssrf_resp.json()["ok"] is False
    assert ssrf_resp.json()["error_code"] == "SSRF_BLOCKED"

    # Public DNS + pinned TLS response verifies signed synthetic probe without mutating revision/outbox
    import airr.modules.destinations.sender as sender_mod

    monkeypatch.setattr(
        sender_mod,
        "resolved_public_ips",
        lambda url, **kwargs: ("ping-target.example.com", "8.8.8.8"),
    )

    observed_headers = {}
    observed_body = b""

    class FakeResponse:
        status = 200

        def read(self, limit):
            return b'{"ok":true}'

    class FakeConnection:
        def __init__(self, hostname, ip, timeout=8.0):
            assert hostname == "ping-target.example.com"
            assert ip == "8.8.8.8"

        def request(self, method, path, body, headers):
            nonlocal observed_body
            observed_body = body
            observed_headers.update(headers)

        def getresponse(self):
            return FakeResponse()

        def close(self):
            pass

    monkeypatch.setattr(sender_mod, "PinnedHTTPSConnection", FakeConnection)
    ok_resp = client.post(f"/api/v1/destinations/{dest_id}/ping", headers=headers)
    assert ok_resp.status_code == 200
    body_json = ok_resp.json()
    assert body_json["ok"] is True
    assert body_json["status_code"] == 200
    assert body_json["resolved_host"] == "ping-target.example.com"
    assert body_json["resolved_ip"] == "8.8.8.8"
    assert body_json["signed_probe"] is True
    assert signing_secret not in ok_resp.text

    assert observed_headers["X-AIRR-Probe"] == "true"
    assert observed_headers["X-Key-ID"] == "ping_k1"
    assert observed_headers["X-Signature"].startswith("sha256=")
    parsed_probe = json.loads(observed_body.decode("utf-8"))
    assert parsed_probe["event"] == "airr.destination.ping"
    assert parsed_probe["destination_id"] == dest_id

    with app.state.test_sf() as db:
        dest = db.get(Destination, dest_id)
        assert dest.revision == 1
        assert dest.version == 0
        assert db.scalar(select(func.count()).select_from(Delivery)) == 0
        ping_audits = db.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "DESTINATION_PING_TESTED")
        ).all()
        assert len(ping_audits) == 2
        assert ping_audits[-1].new_status == "OK"
