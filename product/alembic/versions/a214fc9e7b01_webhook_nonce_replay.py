"""Persist webhook nonce replay evidence.

Revision ID: a214fc9e7b01
Revises: f721b3c90124
"""

import sqlalchemy as sa
from alembic import op

revision = "a214fc9e7b01"
down_revision = "f721b3c90124"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "webhook_nonces",
        sa.Column("source_id", sa.String(50), nullable=False),
        sa.Column("nonce_digest", sa.String(64), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"]),
        sa.PrimaryKeyConstraint("source_id", "nonce_digest"),
    )
    op.create_index("ix_webhook_nonce_seen", "webhook_nonces", ["seen_at"])


def downgrade() -> None:
    op.drop_index("ix_webhook_nonce_seen", table_name="webhook_nonces")
    op.drop_table("webhook_nonces")
