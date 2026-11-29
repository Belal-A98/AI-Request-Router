"""Enforce source references and add fenced leases.

Revision ID: f721b3c90124
Revises: b36201fa19ac
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "f721b3c90124"
down_revision = "b36201fa19ac"
branch_labels = None
depends_on = None

CHECKS = (
    ("ck_request_external_id", "length(trim(external_id)) BETWEEN 1 AND 120"),
    ("ck_request_subject", "length(trim(subject)) BETWEEN 1 AND 200"),
    ("ck_request_message", "length(trim(message)) BETWEEN 1 AND 10000"),
)


def upgrade() -> None:
    conn = op.get_bind()
    now = datetime.now(UTC)
    found = conn.execute(sa.text("SELECT id FROM sources WHERE id = 'default'")).first()
    if found is None:
        conn.execute(
            sa.text(
                "INSERT INTO sources (id, key_digest, enabled, created_at, updated_at) "
                "VALUES (:id, :digest, :enabled, :created_at, :updated_at)"
            ),
            {
                "id": "default",
                "digest": "0" * 64,
                "enabled": True,
                "created_at": now,
                "updated_at": now,
            },
        )
    orphans = conn.execute(
        sa.text(
            "SELECT DISTINCT r.source_id FROM requests r "
            "LEFT JOIN sources s ON s.id = r.source_id "
            "WHERE s.id IS NULL LIMIT 1"
        )
    ).first()
    if orphans is not None:
        raise RuntimeError("Unresolved request source references; reconcile before migration")

    with op.batch_alter_table("requests", recreate="auto") as batch:
        batch.create_foreign_key("fk_requests_source_id_sources", "sources", ["source_id"], ["id"])
        for name, condition in CHECKS:
            batch.create_check_constraint(name, condition)

    for name in ("jobs", "deliveries"):
        op.add_column(name, sa.Column("lease_token", sa.String(36), nullable=True))
        op.add_column(
            name, sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    for name in ("deliveries", "jobs"):
        op.drop_column(name, "lease_expires_at")
        op.drop_column(name, "lease_token")

    with op.batch_alter_table("requests", recreate="auto") as batch:
        for name, _ in reversed(CHECKS):
            batch.drop_constraint(name, type_="check")
        batch.drop_constraint("fk_requests_source_id_sources", type_="foreignkey")
