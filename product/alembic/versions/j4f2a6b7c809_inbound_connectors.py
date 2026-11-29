"""Add inbound mapped webhook and IMAP connector columns to sources.

Revision ID: j4f2a6b7c809
Revises: i3e1f5a6b708
Create Date: 2026-11-25 14:45:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "j4f2a6b7c809"
down_revision = "i3e1f5a6b708"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sources") as batch:
        batch.add_column(
            sa.Column("connector_type", sa.String(24), nullable=False, server_default="api_webhook")
        )
        batch.add_column(sa.Column("field_mapping", sa.JSON(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("imap_config", sa.JSON(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("imap_credentials_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sources") as batch:
        batch.drop_column("imap_credentials_encrypted")
        batch.drop_column("imap_config")
        batch.drop_column("field_mapping")
        batch.drop_column("connector_type")
