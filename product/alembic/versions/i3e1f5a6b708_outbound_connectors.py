"""Add structured outbound connector columns to destinations.

Revision ID: i3e1f5a6b708
Revises: h2d0e4f5a607
Create Date: 2026-11-25 12:30:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "i3e1f5a6b708"
down_revision = "h2d0e4f5a607"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("destinations") as batch:
        batch.add_column(
            sa.Column("connector_type", sa.String(20), nullable=False, server_default="webhook")
        )
        batch.add_column(
            sa.Column("connector_config", sa.JSON(), nullable=False, server_default="{}")
        )
        batch.add_column(sa.Column("connector_credentials_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("destinations") as batch:
        batch.drop_column("connector_credentials_encrypted")
        batch.drop_column("connector_config")
        batch.drop_column("connector_type")
