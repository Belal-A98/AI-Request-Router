"""Immutable, versioned approval payloads; no implicit sharing of request text."""

import hashlib
import json

from ...core.problem import APIProblem


def approval_payload(
    request,
    destination,
    approval,
    delivery_id,
    approved_at,
    *,
    approval_mode="human",
    policy_revision=None,
):
    policy = destination.payload_policy if destination else "metadata_only"
    fields = destination.shared_fields if destination else {}
    if policy not in {"metadata_only", "approved_details"}:
        raise APIProblem(422, "INVALID_PAYLOAD_POLICY", "Unsupported sharing policy")
    snapshot = {
        "schema_version": 2 if approval_mode == "policy" else 1,
        "event_id": delivery_id,
        "delivery_id": delivery_id,
        "request_id": request.id,
        "source_id": request.source_id,
        "category": approval.category,
        "priority": approval.priority,
        "status": "APPROVED",
        "approved_at": approved_at.isoformat(),
    }
    if approval_mode == "policy":
        snapshot["approval_mode"] = "policy"
        snapshot["approval_policy_revision"] = policy_revision
    if policy == "approved_details":
        allowed = {name for name, enabled in fields.items() if enabled is True}
        if not allowed or not allowed <= {"subject", "message"}:
            raise APIProblem(422, "SHARING_NOT_APPROVED", "Explicit field allowlist required")
        snapshot["details"] = {name: getattr(request, name) for name in sorted(allowed)}
    raw = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    if len(raw) > 65536:
        raise APIProblem(422, "DELIVERY_TOO_LARGE", "Approved delivery exceeds its size limit")
    return snapshot, raw, hashlib.sha256(raw).hexdigest(), policy, fields


def verified_payload(delivery):
    raw = delivery.payload_canonical_bytes
    if (
        not raw
        or not delivery.payload_sha256
        or hashlib.sha256(raw).hexdigest() != delivery.payload_sha256
    ):
        raise APIProblem(409, "INVALID_SNAPSHOT", "Delivery requires a verified approval snapshot")
    if json.loads(raw) != delivery.payload_snapshot:
        raise APIProblem(409, "INVALID_SNAPSHOT", "Approved snapshot does not match stored bytes")
    return raw
