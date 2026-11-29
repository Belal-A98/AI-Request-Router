"""API and signed webhook intake share one source protection budget."""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime

from airr.core.limits import consume_limit


def test_signed_webhook_cannot_bypass_an_exhausted_source_api_budget(
    client, app, source_headers, monkeypatch
):
    fixed_now = datetime.now(UTC).replace(second=30, microsecond=0)
    monkeypatch.setattr("airr.core.limits.database_now", lambda db: fixed_now)
    for _ in range(59):
        consume_limit(
            app.state.test_sf, app.state.settings.protection_key, "source", "default", 60, 60
        )
    body = {"external_id": "source-limit", "subject": "Synthetic invoice", "message": "Synthetic"}
    accepted = client.post("/api/v1/requests", headers=source_headers, json=body)
    assert accepted.status_code == 202
    raw = json.dumps({**body, "external_id": "webhook-limit"}).encode()
    timestamp, nonce = str(int(time.time())), "synthetic-limit-nonce-0123456789"
    digest = hmac.new(
        app.state.settings.webhook_secret.encode(),
        timestamp.encode() + b"." + nonce.encode() + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    response = client.post(
        "/api/v1/webhooks/intake",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Timestamp": timestamp,
            "X-Nonce": nonce,
            "X-Signature": "sha256=" + digest,
        },
    )
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    assert int(response.headers["Retry-After"]) > 0
