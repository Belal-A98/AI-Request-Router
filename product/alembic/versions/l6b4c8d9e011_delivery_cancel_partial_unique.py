"""Replace uq_delivery_request with partial unique index allowing cancelled delivery history.

Revision ID: l6b4c8d9e011
Revises: k5a3b7c8d910
"""

import sqlalchemy as sa
from alembic import op

revision = "l6b4c8d9e011"
down_revision = "k5a3b7c8d910"
branch_labels = depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("deliveries") as batch:
        batch.drop_constraint("uq_delivery_request", type_="unique")
    op.create_index(
        "ux_delivery_active_request",
        "deliveries",
        ["request_id"],
        unique=True,
        sqlite_where=sa.text("status != 'CANCELLED'"),
        postgresql_where=sa.text("status != 'CANCELLED'"),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Destructive downgrade is disabled; use a tested forward fix or isolated backup restore"
    )
