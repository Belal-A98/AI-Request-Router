"""Human authentication, destinations, delivery outcomes and audit metadata.

Revision ID: b214da91f6c0
Revises: a214fc9e7b01
"""

import sqlalchemy as sa
from alembic import op

revision = "b214da91f6c0"
down_revision = "a214fc9e7b01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('admin','reviewer')", name="ck_user_role"),
    )
    op.create_table(
        "browser_sessions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("csrf_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_browser_sessions_user", "browser_sessions", ["user_id"])
    op.create_table(
        "destinations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("secret_ref", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("deliveries") as batch:
        batch.add_column(sa.Column("destination_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("next_attempt_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("sent_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("last_status_code", sa.Integer()))
        batch.add_column(sa.Column("last_error_code", sa.String(40)))
        batch.create_foreign_key(
            "fk_delivery_destination", "destinations", ["destination_id"], ["id"]
        )
    op.create_index("ix_delivery_retry_due", "deliveries", ["status", "next_attempt_at"])

    with op.batch_alter_table("audit_events") as batch:
        batch.alter_column("request_id", existing_type=sa.String(36), nullable=True)
        batch.add_column(sa.Column("actor_id", sa.String(36)))
        batch.add_column(sa.Column("trace_id", sa.String(36)))
        batch.add_column(sa.Column("reason_digest", sa.String(64)))
        batch.add_column(sa.Column("previous_status", sa.String(40)))
        batch.add_column(sa.Column("new_status", sa.String(40)))


def downgrade() -> None:
    connection = op.get_bind()
    global_events = connection.execute(
        sa.text("SELECT 1 FROM audit_events WHERE request_id IS NULL LIMIT 1")
    ).first()
    if global_events is not None:
        raise RuntimeError("Cannot downgrade while global audit events exist; preserve records")
    with op.batch_alter_table("audit_events") as batch:
        for name in ("new_status", "previous_status", "trace_id", "reason_digest", "actor_id"):
            batch.drop_column(name)
        batch.alter_column("request_id", existing_type=sa.String(36), nullable=False)
    op.drop_index("ix_delivery_retry_due", table_name="deliveries")
    with op.batch_alter_table("deliveries") as batch:
        batch.drop_constraint("fk_delivery_destination", type_="foreignkey")
        for name in (
            "last_error_code",
            "last_status_code",
            "sent_at",
            "next_attempt_at",
            "destination_id",
        ):
            batch.drop_column(name)
    op.drop_table("destinations")
    op.drop_index("ix_browser_sessions_user", table_name="browser_sessions")
    op.drop_table("browser_sessions")
    op.drop_table("users")
