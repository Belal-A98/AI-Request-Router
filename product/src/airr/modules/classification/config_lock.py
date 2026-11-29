"""Serialize short AI configuration reads/reservations with configuration updates."""

from sqlalchemy import text


def lock_ai_config(db):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(810052, 1)"))
