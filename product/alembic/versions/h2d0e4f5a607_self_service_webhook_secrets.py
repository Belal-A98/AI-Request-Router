"""Add self-service encrypted source webhook secrets and destination security columns.

Revision ID: h2d0e4f5a607
Revises: g1c9d3e4f506
Create Date: 2026-11-25 08:50:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "h2d0e4f5a607"
down_revision = "g1c9d3e4f506"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sources") as batch:
        batch.add_column(sa.Column("webhook_secret_encrypted", sa.Text(), nullable=True))

    with op.batch_alter_table("destinations") as batch:
        batch.add_column(sa.Column("signing_secret_encrypted", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column("host_approved", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("destinations") as batch:
        batch.drop_column("host_approved")
        batch.drop_column("signing_secret_encrypted")

    with op.batch_alter_table("sources") as batch:
        batch.drop_column("webhook_secret_encrypted")
