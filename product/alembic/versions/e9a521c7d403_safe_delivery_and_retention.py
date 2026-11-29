"""Expand safety metadata and quarantine unverified legacy outbound work.

Revision ID: e9a521c7d403
Revises: d4821a99ef01
"""

import hashlib
import hmac
import os
import unicodedata

import sqlalchemy as sa
from alembic import op

revision = "e9a521c7d403"
down_revision = "d4821a99ef01"
branch_labels = depends_on = None


def upgrade():
    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("next_run_at", sa.DateTime(timezone=True)))
    with op.batch_alter_table("requests") as batch:
        batch.add_column(
            sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("approved_by", sa.String(36)))
        batch.add_column(sa.Column("approved_at", sa.DateTime(timezone=True)))
    with op.batch_alter_table("deliveries") as batch:
        batch.add_column(sa.Column("retry_cycle", sa.Integer(), nullable=False, server_default="0"))
        for column in ("first_send_at", "dedupe_until", "redacted_at"):
            batch.add_column(sa.Column(column, sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("blocked_reason", sa.String(80)))
    for table in ("audit_events", "delivery_attempts"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("quiescence_receipt", sa.String(200)))
    connection = op.get_bind()
    metadata = sa.MetaData()
    requests = sa.Table("requests", metadata, autoload_with=connection)
    deliveries = sa.Table("deliveries", metadata, autoload_with=connection)
    jobs = sa.Table("jobs", metadata, autoload_with=connection)
    key = os.environ.get("AIRR_DEDUPE_KEY", "")
    rows = connection.execute(
        sa.select(requests.c.id, requests.c.source_id, requests.c.external_id)
    )
    for row in rows:
        if len(key) < 32:
            raise RuntimeError(
                "AIRR_DEDUPE_KEY is required to backfill existing request identifiers"
            )
        normalized = unicodedata.normalize("NFC", row.external_id.strip())
        digest = hmac.new(
            key.encode(), (row.source_id + "." + normalized).encode(), hashlib.sha256
        ).hexdigest()
        connection.execute(
            requests.update()
            .where(requests.c.id == row.id)
            .values(external_id_digest=digest, hash_version=0)
        )
    for row in connection.execute(sa.select(deliveries)):
        count = max(row.attempts or 0, row.attempts_total or 0)
        values = {"kind": row.destination, "attempts_total": count}
        if row.destination == "webhook" and row.status not in {"SENT", "CLOSED_UNRESOLVED"}:
            # Historical approvals are not silently rewritten or re-signed.
            values.update(
                status="UNKNOWN",
                blocked_reason="LEGACY_APPROVAL_REVIEW",
                lease_token=None,
                lease_expires_at=None,
            )
            connection.execute(
                requests.update()
                .where(requests.c.id == row.request_id)
                .values(
                    status="DELIVERY_UNKNOWN",
                    failure_stage="delivery",
                    version=requests.c.version + 1,
                )
            )
        connection.execute(deliveries.update().where(deliveries.c.id == row.id).values(**values))
    for row in connection.execute(sa.select(jobs.c.id, jobs.c.attempts, jobs.c.attempts_total)):
        connection.execute(
            jobs.update()
            .where(jobs.c.id == row.id)
            .values(attempts_total=max(row.attempts or 0, row.attempts_total or 0))
        )
    op.create_index(
        "uq_request_source_external_digest",
        "requests",
        ["source_id", "external_id_digest"],
        unique=True,
    )
    with op.batch_alter_table("deliveries") as batch:
        batch.create_check_constraint(
            "ck_delivery_attempts_nonnegative", "attempts_total >= 0 AND cycle_attempts >= 0"
        )
        batch.create_check_constraint(
            "ck_delivery_lease_pair", "(lease_token IS NULL) = (lease_expires_at IS NULL)"
        )


def downgrade():
    raise RuntimeError(
        "Destructive downgrade is disabled; use a tested forward fix or isolated backup restore"
    )
