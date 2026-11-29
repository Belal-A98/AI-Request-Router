"""Approval payload invariants are independent of HTTP transport and locale."""

import hashlib
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from airr.core.problem import APIProblem
from airr.modules.delivery.payload import approval_payload, verified_payload


def test_metadata_bytes_are_complete_and_never_include_raw_identifier_or_text():
    req = SimpleNamespace(
        id="req",
        source_id="source",
        external_id="private@email.invalid",
        subject="Private subject",
        message="Private message",
    )
    approval = SimpleNamespace(category="billing", priority="normal")
    snapshot, raw, digest, policy, fields = approval_payload(
        req, None, approval, "delivery", datetime.now(UTC)
    )
    assert snapshot["event_id"] == snapshot["delivery_id"] == "delivery"
    assert not {"external_id", "subject", "message", "details"} & snapshot.keys()
    assert digest == hashlib.sha256(raw).hexdigest()
    assert (
        verified_payload(
            SimpleNamespace(
                payload_snapshot=snapshot, payload_canonical_bytes=raw, payload_sha256=digest
            )
        )
        == raw
    )


def test_missing_snapshot_blocks_delivery_instead_of_falling_back_to_request_text():
    with pytest.raises(APIProblem) as exc:
        verified_payload(SimpleNamespace(payload_canonical_bytes=None, payload_sha256=None))
    assert exc.value.code == "INVALID_SNAPSHOT"


def test_details_require_explicit_allowlist():
    req = SimpleNamespace(id="req", source_id="source", subject="Allowed", message="Forbidden")
    dest = SimpleNamespace(payload_policy="approved_details", shared_fields={"subject": True})
    result = approval_payload(
        req, dest, SimpleNamespace(category="sales", priority="normal"), "d", datetime.now(UTC)
    )
    assert result[0]["details"] == {"subject": "Allowed"}
    dest.shared_fields = {"password": True}
    with pytest.raises(APIProblem):
        approval_payload(
            req, dest, SimpleNamespace(category="sales", priority="normal"), "d", datetime.now(UTC)
        )
