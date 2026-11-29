"""Add encrypted runtime BYOK AI provider configuration table.

Revision ID: f8b410d2a904
Revises: e9a521c7d403
"""

import sqlalchemy as sa
from alembic import op

revision = "f8b410d2a904"
down_revision = "e9a521c7d403"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "ai_provider_configs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("classifier_mode", sa.String(16), nullable=False, server_default="rules"),
        sa.Column(
            "base_url",
            sa.String(500),
            nullable=False,
            server_default="https://api.openai.com/v1",
        ),
        sa.Column("model", sa.String(120), nullable=False, server_default="gemini-flash-lite"),
        sa.Column(
            "allow_private_endpoint", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("api_key_ciphertext", sa.Text(), nullable=True),
        sa.Column("daily_budget_microunits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reservation_microunits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_cost_microunits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_cost_microunits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("price_reference", sa.String(120), nullable=False, server_default=""),
        sa.Column("operator_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "classifier_mode IN ('rules', 'llm', 'hybrid')", name="ck_ai_config_mode"
        ),
        sa.CheckConstraint(
            "daily_budget_microunits >= 0 AND reservation_microunits >= 0 "
            "AND input_cost_microunits >= 0 AND output_cost_microunits >= 0",
            name="ck_ai_config_budget_nonnegative",
        ),
        sa.CheckConstraint("version >= 1", name="ck_ai_config_version_positive"),
    )


def downgrade():
    raise RuntimeError(
        "Destructive downgrade is disabled; use a tested forward fix or isolated backup restore"
    )
