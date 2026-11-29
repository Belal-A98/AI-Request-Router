"""Atomic shared fixed-window limits with private HMAC identities."""

import hashlib
import hmac
from datetime import timedelta

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .problem import APIProblem
from .ratelimit_models import RateLimitBucket
from .transactions import database_now


def consume_limit(sf, key: str, scope: str, identity: str, limit: int, seconds: int):
    digest = hmac.new(key.encode(), identity.encode(), hashlib.sha256).hexdigest()
    try:
        with sf.begin() as db:
            now = database_now(db)
            start = now - timedelta(
                seconds=int(now.timestamp()) % seconds, microseconds=now.microsecond
            )
            expires = start + timedelta(seconds=seconds)
            table = RateLimitBucket
            insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
            statement = insert(table).values(
                scope=scope,
                key_digest=digest,
                window_start=start,
                count=1,
                expires_at=expires + timedelta(hours=2),
            )
            statement = statement.on_conflict_do_update(
                index_elements=[table.scope, table.key_digest, table.window_start],
                set_={"count": table.count + 1},
                where=table.count < limit,
            ).returning(table.count)
            accepted = db.execute(statement).scalar_one_or_none()
            db.execute(delete(table).where(table.expires_at < now))
        if accepted is None:
            raise APIProblem(
                429,
                "RATE_LIMITED",
                "Request limit reached; retry later",
                headers={"Retry-After": str(max(1, int((expires - now).total_seconds())))},
            )
    except APIProblem:
        raise
    except Exception:
        raise APIProblem(
            503, "PROTECTION_UNAVAILABLE", "Protection storage is unavailable"
        ) from None
