"""Add dynamic routing_categories table and widen category columns.

Revision ID: g1c9d3e4f506
Revises: f8b410d2a904
"""

import json

import sqlalchemy as sa
from alembic import op

from airr.modules.classification.rules import DEFAULT_CATEGORY_SEEDS

revision = "g1c9d3e4f506"
down_revision = "f8b410d2a904"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "routing_categories",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name_en", sa.String(80), nullable=False),
        sa.Column("name_ar", sa.String(80), nullable=False),
        sa.Column("keywords_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("prompt_instruction", sa.String(400), nullable=False, server_default=""),
        sa.Column("default_priority", sa.String(20), nullable=False, server_default="normal"),
        sa.Column(
            "default_destination_id",
            sa.String(36),
            sa.ForeignKey("destinations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "default_priority IN ('low', 'normal', 'high')",
            name="ck_routing_category_priority",
        ),
        sa.CheckConstraint("version >= 1", name="ck_routing_category_version_positive"),
    )
    with op.batch_alter_table("requests") as batch:
        batch.alter_column(
            "category",
            existing_type=sa.String(20),
            type_=sa.String(50),
            existing_nullable=True,
        )
    with op.batch_alter_table("classifications") as batch:
        batch.alter_column(
            "proposed_category",
            existing_type=sa.String(16),
            type_=sa.String(50),
            existing_nullable=True,
        )
    table = sa.table(
        "routing_categories",
        sa.column("id", sa.String),
        sa.column("name_en", sa.String),
        sa.column("name_ar", sa.String),
        sa.column("keywords_json", sa.Text),
        sa.column("prompt_instruction", sa.String),
        sa.column("default_priority", sa.String),
        sa.column("default_destination_id", sa.String),
        sa.column("enabled", sa.Boolean),
        sa.column("display_order", sa.Integer),
        sa.column("version", sa.Integer),
    )
    op.bulk_insert(
        table,
        [
            {
                "id": c["id"],
                "name_en": c["name_en"],
                "name_ar": c["name_ar"],
                "keywords_json": json.dumps(list(c["keywords"]), ensure_ascii=False),
                "prompt_instruction": c["prompt_instruction"],
                "default_priority": c["default_priority"],
                "default_destination_id": None,
                "enabled": bool(c["enabled"]),
                "display_order": int(c["display_order"]),
                "version": 1,
            }
            for c in DEFAULT_CATEGORY_SEEDS
        ],
    )


def downgrade():
    raise RuntimeError(
        "Destructive downgrade is disabled; use a tested forward fix or isolated backup restore"
    )
