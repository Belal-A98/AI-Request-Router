"""Receiver proof and retry horizon are checked for every external send."""

from datetime import timedelta

from ...core.transactions import aware


def retry_is_safe(destination, delivery, now):
    if not destination or destination.receiver_idempotency_capability != "VERIFIED":
        return False
    if (
        not destination.proof_ref
        or not destination.proof_verified_at
        or not destination.proof_expires_at
    ):
        return False
    if aware(destination.proof_expires_at) <= now:
        return False
    retention = destination.dedupe_retention_seconds
    if retention is None or retention < 604800:
        return False
    first = aware(delivery.first_send_at) if delivery.first_send_at else now
    horizon = first + timedelta(seconds=retention)
    if delivery.dedupe_until:
        horizon = min(horizon, aware(delivery.dedupe_until))
    return now < horizon and delivery.attempts_total < 10 and delivery.cycle_attempts < 3
