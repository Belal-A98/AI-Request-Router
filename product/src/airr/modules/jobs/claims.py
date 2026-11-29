"""Compare-and-swap lease claims, with no automatic external-send replay."""

from datetime import timedelta

from sqlalchemy import and_, or_, select, update

from ...core.identifiers import new_id
from ...core.transactions import database_now

LEASE_SECONDS = 90


def claim_next(session, model, *, external_enabled: bool = True):
    current = database_now(session)
    stale = current - timedelta(seconds=LEASE_SECONDS)
    pending = model.status == "PENDING"
    expired = and_(
        model.status == "CLAIMED",
        or_(
            model.lease_expires_at <= current,
            and_(
                model.lease_expires_at.is_(None),
                model.claimed_at < stale,
            ),
        ),
    )
    if hasattr(model, "destination"):
        pending = and_(
            pending, or_(model.next_attempt_at.is_(None), model.next_attempt_at <= current)
        )
        # An external receiver may already have accepted a crashed worker's send.
        expired = and_(expired, model.destination == "internal")
        retry = and_(
            model.status == "RETRY_WAITING",
            or_(model.next_attempt_at <= current, model.next_attempt_at.is_(None)),
        )
        eligible = or_(pending, expired, retry)
        if not external_enabled:
            eligible = and_(eligible, model.destination == "internal")
    else:
        pending = and_(pending, or_(model.next_run_at.is_(None), model.next_run_at <= current))
        eligible = or_(pending, expired)

    query = select(model).where(eligible).order_by(model.id).limit(1)
    bind = session.get_bind()
    if bind and getattr(bind.dialect, "name", "") == "postgresql":
        query = query.with_for_update(skip_locked=True)
    row = session.scalars(query).first()
    if row is None:
        return None
    token = new_id()
    updated = session.execute(
        update(model)
        .where(model.id == row.id, eligible)
        .values(
            status="CLAIMED",
            claimed_at=current,
            lease_token=token,
            lease_expires_at=current + timedelta(seconds=LEASE_SECONDS),
            attempts=model.attempts + 1,
        )
        .execution_options(synchronize_session=False)
    ).rowcount
    if updated != 1:
        return None
    return row.id, row.request_id, token
