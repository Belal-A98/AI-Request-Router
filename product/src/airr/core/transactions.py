"""Database-time and row-lock helpers shared by state transitions."""

from datetime import UTC

from sqlalchemy import func, select, text


def aware(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def database_now(db):
    return aware(db.scalar(select(func.current_timestamp())))


def locked(db, model, identity):
    return db.scalar(select(model).where(model.id == identity).with_for_update())


def admin_lock(db):
    """Serialize every account mutation, including initial CLI provisioning."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(716475201923)"))
