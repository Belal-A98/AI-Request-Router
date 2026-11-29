"""Durable per-attempt AI budget reservation ledger and atomic daily cap enforcement."""

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ...core.identifiers import new_id
from ...core.problem import APIProblem
from ...core.transactions import aware, database_now, locked
from ..audit.models import AuditEvent
from ..jobs.models import Job
from .models import AIBudgetReservation, ProviderBudgetBucket

INSTANCE_BUDGET_KEY = "instance"


def _effective_model(settings) -> str:
    return (getattr(settings, "llm_model", None) or "")[:120]


def reserve(
    db,
    settings,
    job,
    *,
    request_id: str | None = None,
    attempt_no: int | None = None,
    lease_token: str | None = None,
    lease_expires_at=None,
    now=None,
    kind: str = "classification",
) -> str:
    amount = settings.llm_reservation
    if amount <= 0 or settings.llm_daily_budget <= 0 or not settings.llm_price_reference:
        raise APIProblem(
            503,
            "BUDGET_NOT_CONFIGURED",
            "Provider pricing and a positive budget must be configured",
        )
    current = now or database_now(db)
    day = current.date()
    provider = INSTANCE_BUDGET_KEY
    table = ProviderBudgetBucket
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    db.execute(
        insert(table)
        .values(
            provider_id=provider,
            day_utc=day,
            reserved_microunits=0,
            used_microunits=0,
            overrun_microunits=0,
            limit_microunits=settings.llm_daily_budget,
            version=0,
        )
        .on_conflict_do_nothing(index_elements=[table.provider_id, table.day_utc])
    )
    changed = db.execute(
        update(table)
        .where(
            table.provider_id == provider,
            table.day_utc == day,
            table.used_microunits + table.reserved_microunits + amount <= settings.llm_daily_budget,
        )
        .values(
            reserved_microunits=table.reserved_microunits + amount,
            limit_microunits=settings.llm_daily_budget,
            version=table.version + 1,
        )
    ).rowcount
    if changed != 1:
        raise APIProblem(429, "PROVIDER_BUDGET_EXHAUSTED", "Daily provider budget is exhausted")
    res_id = new_id()
    job_id = getattr(job, "id", None)
    req_id = request_id or getattr(job, "request_id", None)
    att = attempt_no if attempt_no is not None else (getattr(job, "attempts_total", 1) or 1)
    ltok = lease_token if lease_token is not None else getattr(job, "lease_token", None)
    lexp = (
        lease_expires_at if lease_expires_at is not None else getattr(job, "lease_expires_at", None)
    )
    db.add(
        AIBudgetReservation(
            id=res_id,
            kind=kind,
            job_id=job_id,
            request_id=req_id,
            attempt_no=att,
            lease_token=ltok,
            lease_expires_at=lexp,
            provider_id=provider,
            model=_effective_model(settings),
            day_utc=day,
            status="RESERVED",
            reserved_microunits=amount,
            overrun_microunits=0,
        )
    )
    db.flush()
    job.budget_reservation_id = res_id
    job.budget_reserved_microunits = amount
    return res_id


def mark_call_started(db, reservation_id: str, now=None) -> bool:
    """Record durably that an outbound LLM network call is about to begin."""
    current = now or database_now(db)
    changed = db.execute(
        update(AIBudgetReservation)
        .where(AIBudgetReservation.id == reservation_id, AIBudgetReservation.status == "RESERVED")
        .values(status="CALL_STARTED", call_started_at=current, updated_at=current)
    ).rowcount
    return changed == 1


def release_reservation(db, reservation_id: str, now=None) -> bool:
    """Release an unused RESERVED hold before network execution; never frees CALL_STARTED."""
    current = now or database_now(db)
    res = db.scalar(
        select(AIBudgetReservation)
        .where(AIBudgetReservation.id == reservation_id)
        .with_for_update()
    )
    if res is None or res.status != "RESERVED":
        return False
    changed = db.execute(
        update(AIBudgetReservation)
        .where(AIBudgetReservation.id == reservation_id, AIBudgetReservation.status == "RESERVED")
        .values(
            status="RELEASED",
            settled_microunits=0,
            settled_at=current,
            updated_at=current,
        )
    ).rowcount
    if changed != 1:
        return False
    db.execute(
        update(ProviderBudgetBucket)
        .where(
            ProviderBudgetBucket.provider_id == res.provider_id,
            ProviderBudgetBucket.day_utc == res.day_utc,
        )
        .values(
            reserved_microunits=ProviderBudgetBucket.reserved_microunits - res.reserved_microunits,
            version=ProviderBudgetBucket.version + 1,
        )
    )
    return True


def _settle_legacy_tuple(db, reservation, actual_cost=None):
    provider, day, reserved = reservation
    cost = reserved if actual_cost is None else max(0, int(actual_cost))
    overrun = max(0, cost - reserved)
    table = ProviderBudgetBucket
    db.execute(
        update(table)
        .where(table.provider_id == provider, table.day_utc == day)
        .values(
            reserved_microunits=table.reserved_microunits - reserved,
            used_microunits=table.used_microunits + cost,
            overrun_microunits=table.overrun_microunits + overrun,
            version=table.version + 1,
        )
    )


def settle(db, reservation, actual_cost=None, *, request_id: str | None = None, now=None):
    """Idempotently settle reserved AI budget, recording uncapped actual overrun if incurred."""
    if not isinstance(reservation, str):
        return _settle_legacy_tuple(db, reservation, actual_cost)
    current = now or database_now(db)
    res = db.scalar(
        select(AIBudgetReservation).where(AIBudgetReservation.id == reservation).with_for_update()
    )
    if res is None:
        return
    # Missing or untrusted usage consumes the full reservation conservatively.
    cost = res.reserved_microunits if actual_cost is None else max(0, int(actual_cost))
    overrun = max(0, cost - res.reserved_microunits)
    changed = db.execute(
        update(AIBudgetReservation)
        .where(
            AIBudgetReservation.id == res.id,
            AIBudgetReservation.status.in_(["RESERVED", "CALL_STARTED"]),
        )
        .values(
            status="SETTLED",
            settled_microunits=cost,
            overrun_microunits=overrun,
            settled_at=current,
            updated_at=current,
        )
    ).rowcount
    if changed == 1:
        db.execute(
            update(ProviderBudgetBucket)
            .where(
                ProviderBudgetBucket.provider_id == res.provider_id,
                ProviderBudgetBucket.day_utc == res.day_utc,
            )
            .values(
                reserved_microunits=ProviderBudgetBucket.reserved_microunits
                - res.reserved_microunits,
                used_microunits=ProviderBudgetBucket.used_microunits + cost,
                overrun_microunits=ProviderBudgetBucket.overrun_microunits + overrun,
                version=ProviderBudgetBucket.version + 1,
            )
        )
        if overrun > 0:
            db.add(
                AuditEvent(
                    request_id=request_id or res.request_id,
                    event_type="BUDGET_OVERRUN_RECORDED",
                    actor_type="worker",
                    previous_status=str(res.reserved_microunits),
                    new_status=str(cost),
                )
            )
        return
    if res.status == "UNKNOWN_CHARGED" and overrun > res.overrun_microunits:
        already_charged = res.settled_microunits or res.reserved_microunits
        delta = max(0, cost - already_charged)
        if delta > 0:
            extra_changed = db.execute(
                update(AIBudgetReservation)
                .where(
                    AIBudgetReservation.id == res.id,
                    AIBudgetReservation.status == "UNKNOWN_CHARGED",
                )
                .values(
                    status="SETTLED",
                    settled_microunits=cost,
                    overrun_microunits=overrun,
                    settled_at=current,
                    updated_at=current,
                )
            ).rowcount
            if extra_changed == 1:
                db.execute(
                    update(ProviderBudgetBucket)
                    .where(
                        ProviderBudgetBucket.provider_id == res.provider_id,
                        ProviderBudgetBucket.day_utc == res.day_utc,
                    )
                    .values(
                        used_microunits=ProviderBudgetBucket.used_microunits + delta,
                        overrun_microunits=ProviderBudgetBucket.overrun_microunits + overrun,
                        version=ProviderBudgetBucket.version + 1,
                    )
                )
                db.add(
                    AuditEvent(
                        request_id=request_id or res.request_id,
                        event_type="BUDGET_OVERRUN_RECORDED",
                        actor_type="worker",
                        previous_status=str(already_charged),
                        new_status=str(cost),
                    )
                )


def sweep_stale_reservations(sf) -> dict[str, int]:
    """Reconcile expired pre-call (RELEASED) and mid-call (UNKNOWN_CHARGED) AI budget holds."""
    with sf() as db:
        now = database_now(db)
        ids = db.scalars(
            select(AIBudgetReservation.id)
            .where(
                AIBudgetReservation.status.in_(["RESERVED", "CALL_STARTED"]),
                AIBudgetReservation.lease_expires_at.is_not(None),
                AIBudgetReservation.lease_expires_at <= now,
            )
            .order_by(AIBudgetReservation.created_at)
            .limit(100)
        ).all()
    released = charged = 0
    for res_id in ids:
        with sf.begin() as db:
            reference = db.get(AIBudgetReservation, res_id)
            if reference is None:
                continue
            job = locked(db, Job, reference.job_id) if reference.job_id else None
            res = locked(db, AIBudgetReservation, res_id)
            if res is None or res.status not in {"RESERVED", "CALL_STARTED"}:
                continue
            now = database_now(db)
            if res.lease_expires_at is None or aware(res.lease_expires_at) > now:
                continue
            if res.status == "RESERVED":
                if (
                    job is None
                    or job.status != "CLAIMED"
                    or job.lease_token != res.lease_token
                    or not job.lease_expires_at
                    or aware(job.lease_expires_at) <= now
                ):
                    if release_reservation(db, res.id, now=now):
                        released += 1
            elif res.status == "CALL_STARTED":
                updated = db.execute(
                    update(AIBudgetReservation)
                    .where(
                        AIBudgetReservation.id == res.id,
                        AIBudgetReservation.status == "CALL_STARTED",
                    )
                    .values(
                        status="UNKNOWN_CHARGED",
                        settled_microunits=res.reserved_microunits,
                        settled_at=now,
                        updated_at=now,
                    )
                ).rowcount
                if updated == 1:
                    db.execute(
                        update(ProviderBudgetBucket)
                        .where(
                            ProviderBudgetBucket.provider_id == res.provider_id,
                            ProviderBudgetBucket.day_utc == res.day_utc,
                        )
                        .values(
                            reserved_microunits=ProviderBudgetBucket.reserved_microunits
                            - res.reserved_microunits,
                            used_microunits=ProviderBudgetBucket.used_microunits
                            + res.reserved_microunits,
                            version=ProviderBudgetBucket.version + 1,
                        )
                    )
                    db.add(
                        AuditEvent(
                            request_id=res.request_id,
                            event_type="BUDGET_UNKNOWN_CHARGED",
                            actor_type="worker",
                            previous_status="CALL_STARTED",
                            new_status=str(res.reserved_microunits),
                        )
                    )
                    charged += 1
    return {"released": released, "charged": charged}
