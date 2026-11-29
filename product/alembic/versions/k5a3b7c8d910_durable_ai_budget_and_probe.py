"""Add durable AI budget reservation ledger, overrun tracking, and self-contained probe SQL.

Revision ID: k5a3b7c8d910
Revises: j4f2a6b7c809
"""

import sqlalchemy as sa
from alembic import op

from airr.modules.classification.probe_budget import CHARGE_PROBE_SQL

revision = "k5a3b7c8d910"
down_revision = "j4f2a6b7c809"
branch_labels = depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("provider_budget_buckets") as batch:
        batch.alter_column(
            "provider_id",
            existing_type=sa.String(80),
            type_=sa.String(120),
            existing_nullable=False,
        )
        batch.add_column(
            sa.Column("overrun_microunits", sa.Integer(), nullable=False, server_default="0")
        )

    connection = op.get_bind()
    metadata = sa.MetaData()
    buckets = sa.Table("provider_budget_buckets", metadata, autoload_with=connection)
    legacy_rows = (
        connection.execute(
            sa.select(
                buckets.c.day_utc,
                sa.func.sum(buckets.c.reserved_microunits).label("reserved"),
                sa.func.sum(buckets.c.used_microunits).label("used"),
                sa.func.max(buckets.c.limit_microunits).label("cap"),
            )
            .where(buckets.c.provider_id != "instance")
            .group_by(buckets.c.day_utc)
        )
        .mappings()
        .all()
    )
    # Legacy holds have no per-attempt ledger; charge unknown outcomes conservatively.
    for row in legacy_rows:
        existing = connection.execute(
            sa.select(buckets).where(
                buckets.c.provider_id == "instance", buckets.c.day_utc == row["day_utc"]
            )
        ).first()
        if existing is None:
            connection.execute(
                buckets.insert().values(
                    provider_id="instance",
                    day_utc=row["day_utc"],
                    reserved_microunits=0,
                    used_microunits=int(row["used"] or 0) + int(row["reserved"] or 0),
                    overrun_microunits=0,
                    limit_microunits=int(row["cap"] or 10_000_000),
                    version=1,
                )
            )
        else:
            connection.execute(
                buckets.update()
                .where(buckets.c.provider_id == "instance", buckets.c.day_utc == row["day_utc"])
                .values(
                    reserved_microunits=buckets.c.reserved_microunits,
                    used_microunits=buckets.c.used_microunits
                    + int(row["used"] or 0)
                    + int(row["reserved"] or 0),
                    version=buckets.c.version + 1,
                )
            )
        connection.execute(
            buckets.delete().where(
                buckets.c.provider_id != "instance", buckets.c.day_utc == row["day_utc"]
            )
        )

    op.create_table(
        "ai_budget_reservations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False, server_default="classification"),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("jobs.id"), nullable=True),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("requests.id"), nullable=True),
        sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("lease_token", sa.String(64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider_id", sa.String(120), nullable=False, server_default="instance"),
        sa.Column("model", sa.String(120), nullable=False, server_default=""),
        sa.Column("day_utc", sa.Date(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="RESERVED"),
        sa.Column("reserved_microunits", sa.Integer(), nullable=False),
        sa.Column("settled_microunits", sa.Integer(), nullable=True),
        sa.Column("overrun_microunits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("call_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("job_id", "attempt_no", name="uq_ai_budget_res_job_attempt"),
    )
    op.create_index("ix_ai_budget_res_job", "ai_budget_reservations", ["job_id"])
    op.create_index("ix_ai_budget_res_request", "ai_budget_reservations", ["request_id"])
    op.create_index("ix_ai_budget_res_day", "ai_budget_reservations", ["day_utc"])
    op.create_index(
        "ix_ai_budget_res_status_expires", "ai_budget_reservations", ["status", "lease_expires_at"]
    )

    if connection.dialect.name == "postgresql":
        schema = connection.scalar(sa.text("SELECT current_schema()"))
        quoted_schema = connection.dialect.identifier_preparer.quote_schema(schema)
        ddl = CHARGE_PROBE_SQL.replace("public.", quoted_schema + ".").replace(
            "pg_catalog, public AS", "pg_catalog, " + quoted_schema + " AS"
        )
        connection.execute(sa.text(ddl))


def downgrade() -> None:
    raise RuntimeError(
        "Destructive downgrade is disabled; use a tested forward fix or isolated backup restore"
    )
