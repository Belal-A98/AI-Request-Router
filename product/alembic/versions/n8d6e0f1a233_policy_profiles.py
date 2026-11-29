"""Add opt-in automation policies and named encrypted provider profiles.

Revision ID: n8d6e0f1a233
Revises: m7c5d9e0f122
"""

import sqlalchemy as sa
from alembic import op

revision = "n8d6e0f1a233"
down_revision = "m7c5d9e0f122"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "provider_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("capabilities", sa.Text(), nullable=False, server_default=""),
        sa.Column("instructions", sa.Text(), nullable=False, server_default=""),
        sa.Column("api_key_ciphertext", sa.Text()),
        sa.Column(
            "allow_private_endpoint", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("operator_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("input_cost_microunits", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("output_cost_microunits", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("price_reference", sa.String(500), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "automation_config",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("draft", sa.JSON(), nullable=False),
        sa.Column("active_revision_id", sa.String(36)),
        sa.Column("preview_hash", sa.String(64)),
        sa.Column("preview_actor", sa.String(36)),
        sa.Column("preview_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "policy_revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("profile_versions", sa.JSON(), nullable=False),
        sa.Column("actor_id", sa.String(36), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "automation_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("requests.id"), nullable=False),
        sa.Column("policy_revision_id", sa.String(36)),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(80), nullable=False),
        sa.Column("rule_id", sa.String(80)),
        sa.Column("profile_id", sa.String(36)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_automation_decisions_request_id", "automation_decisions", ["request_id"])
    with op.batch_alter_table("requests") as batch:
        batch.add_column(
            sa.Column("approval_mode", sa.String(16), nullable=False, server_default="human")
        )
        batch.add_column(sa.Column("approval_policy_revision", sa.String(36)))
    with op.batch_alter_table("classifications") as batch:
        batch.add_column(sa.Column("provider_profile_id", sa.String(36)))
        batch.add_column(sa.Column("provider_profile_version", sa.Integer()))
        batch.add_column(sa.Column("policy_revision_id", sa.String(36)))
        batch.add_column(sa.Column("route_rule_id", sa.String(80)))

    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        from airr.modules.automation.probe import PROFILE_PROBE_SQL

        schema = connection.scalar(sa.text("SELECT current_schema()"))
        quoted = connection.dialect.identifier_preparer.quote_schema(schema)
        ddl = PROFILE_PROBE_SQL.replace("public.", quoted + ".").replace(
            "pg_catalog, public AS", "pg_catalog, " + quoted + " AS"
        )
        connection.execute(sa.text(ddl))


def downgrade():
    raise RuntimeError(
        "Destructive downgrade is disabled; restore an independently verified backup"
    )
