"""V5.2 complete canonical schema and 15 entity completion.

Revision ID: d4821a99ef01
Revises: b214da91f6c0
"""

import sqlalchemy as sa
from alembic import op

revision = "d4821a99ef01"
down_revision = "b214da91f6c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Users table extensions
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )

    # 2. Sources table extensions
    with op.batch_alter_table("sources") as batch:
        batch.add_column(
            sa.Column("name", sa.String(80), nullable=False, server_default="Default Source")
        )
        batch.add_column(sa.Column("hmac_secret_ref", sa.String(80), nullable=True))
        batch.add_column(sa.Column("hmac_current_kid", sa.String(80), nullable=True))
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="0"))

    # 3. Browser sessions extensions
    with op.batch_alter_table("browser_sessions") as batch:
        batch.add_column(
            sa.Column("csrf_key_id", sa.String(80), nullable=False, server_default="k1")
        )
        batch.add_column(
            sa.Column(
                "last_seen_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )
        batch.add_column(sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("reauthenticated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_browser_sessions_expires", "browser_sessions", ["expires_at"])

    # 4. Destinations table extensions
    with op.batch_alter_table("destinations") as batch:
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(
            sa.Column(
                "payload_policy", sa.String(32), nullable=False, server_default="metadata_only"
            )
        )
        batch.add_column(sa.Column("shared_fields", sa.JSON(), nullable=False, server_default="{}"))
        batch.add_column(
            sa.Column(
                "receiver_idempotency_capability",
                sa.String(16),
                nullable=False,
                server_default="UNKNOWN",
            )
        )
        batch.add_column(sa.Column("dedupe_retention_seconds", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("proof_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("proof_expires_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("proof_ref", sa.String(200), nullable=True))

    # 5. Deliveries table extensions
    with op.batch_alter_table("deliveries") as batch:
        batch.add_column(
            sa.Column("kind", sa.String(16), nullable=False, server_default="internal")
        )
        batch.add_column(sa.Column("destination_revision", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("attempts_total", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("cycle_attempts", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(sa.Column("delivery_key", sa.String(64), nullable=True))
        batch.add_column(
            sa.Column(
                "payload_policy", sa.String(32), nullable=False, server_default="metadata_only"
            )
        )
        batch.add_column(sa.Column("shared_fields", sa.JSON(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("payload_snapshot", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("payload_canonical_bytes", sa.LargeBinary(), nullable=True))
        batch.add_column(sa.Column("payload_sha256", sa.String(64), nullable=True))
        batch.add_column(
            sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1")
        )
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )
        batch.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )

    # 6. Jobs table extensions
    with op.batch_alter_table("jobs") as batch:
        batch.add_column(
            sa.Column("attempts_total", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("cycle_attempts", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(sa.Column("last_error_code", sa.String(80), nullable=True))
        batch.add_column(sa.Column("budget_reservation_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("budget_reserved_microunits", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )
        batch.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )

    # 7. Requests table extensions
    with op.batch_alter_table("requests") as batch:
        batch.add_column(sa.Column("external_id_digest", sa.String(64), nullable=True))
        batch.add_column(
            sa.Column("hash_version", sa.Integer(), nullable=False, server_default="1")
        )
        batch.add_column(sa.Column("failure_stage", sa.String(32), nullable=True))
        batch.add_column(sa.Column("redacted_at", sa.DateTime(timezone=True), nullable=True))

    # 8. Audit events extensions
    with op.batch_alter_table("audit_events") as batch:
        batch.add_column(sa.Column("evidence_ref", sa.String(200), nullable=True))

    # 9. Webhook nonces extensions
    with op.batch_alter_table("webhook_nonces") as batch:
        batch.add_column(
            sa.Column(
                "expires_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )
    op.create_index("ix_webhook_nonce_expires", "webhook_nonces", ["expires_at"])

    # 10. Classifications table (ENT-04)
    op.create_table(
        "classifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("requests.id"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False, default=1),
        sa.Column("provider_mode", sa.String(16), nullable=False),
        sa.Column("model_version", sa.String(120), nullable=True),
        sa.Column("prompt_version", sa.String(80), nullable=True),
        sa.Column("proposed_category", sa.String(16), nullable=True),
        sa.Column("proposed_priority", sa.String(16), nullable=True),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, default="VALID"),
        sa.Column("fallback_reason", sa.String(80), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_classifications_request", "classifications", ["request_id"])

    # 11. Idempotency keys table (ENT-09)
    op.create_table(
        "idempotency_keys",
        sa.Column("source_id", sa.String(50), sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("key_digest", sa.String(64), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("requests.id"), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("hash_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("source_id", "key_digest", name="pk_idempotency_keys"),
    )
    op.create_index("ix_idempotency_keys_expires", "idempotency_keys", ["expires_at"])
    op.create_index("ix_idempotency_keys_request", "idempotency_keys", ["request_id"])

    # 12. Delivery attempts table (ENT-12)
    op.create_table(
        "delivery_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("delivery_id", sa.String(36), sa.ForeignKey("deliveries.id"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("lease_token_digest", sa.String(64), nullable=True),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(32), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("evidence_ref", sa.String(200), nullable=True),
        sa.Column("actor_id", sa.String(36), nullable=True),
        sa.UniqueConstraint("delivery_id", "attempt_no", name="uq_delivery_attempt_no"),
    )
    op.create_index("ix_delivery_attempts_delivery", "delivery_attempts", ["delivery_id"])

    # 13. Rate limit buckets table (ENT-13)
    op.create_table(
        "rate_limit_buckets",
        sa.Column("scope", sa.String(32), nullable=False),
        sa.Column("key_digest", sa.String(64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, default=1),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint(
            "scope", "key_digest", "window_start", name="pk_rate_limit_buckets"
        ),
    )
    op.create_index("ix_rate_limit_buckets_expires", "rate_limit_buckets", ["expires_at"])

    # 14. Provider budget buckets table (ENT-14)
    op.create_table(
        "provider_budget_buckets",
        sa.Column("provider_id", sa.String(80), nullable=False),
        sa.Column("day_utc", sa.Date(), nullable=False),
        sa.Column("reserved_microunits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("used_microunits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("limit_microunits", sa.Integer(), nullable=False, server_default="10000000"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("provider_id", "day_utc", name="pk_provider_budget_buckets"),
    )

    # 15. Worker heartbeats table (ENT-15)
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_instance_id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("build_sha", sa.String(40), nullable=False),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_worker_heartbeats_kind_seen", "worker_heartbeats", ["kind", "last_seen_at"])


def downgrade() -> None:
    op.drop_index("ix_worker_heartbeats_kind_seen", table_name="worker_heartbeats")
    op.drop_table("worker_heartbeats")
    op.drop_table("provider_budget_buckets")
    op.drop_index("ix_rate_limit_buckets_expires", table_name="rate_limit_buckets")
    op.drop_table("rate_limit_buckets")
    op.drop_index("ix_delivery_attempts_delivery", table_name="delivery_attempts")
    op.drop_table("delivery_attempts")
    op.drop_index("ix_idempotency_keys_request", table_name="idempotency_keys")
    op.drop_index("ix_idempotency_keys_expires", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
    op.drop_index("ix_classifications_request", table_name="classifications")
    op.drop_table("classifications")

    op.drop_index("ix_webhook_nonce_expires", table_name="webhook_nonces")
    with op.batch_alter_table("webhook_nonces") as batch:
        batch.drop_column("expires_at")

    with op.batch_alter_table("audit_events") as batch:
        batch.drop_column("evidence_ref")

    with op.batch_alter_table("requests") as batch:
        batch.drop_column("redacted_at")
        batch.drop_column("failure_stage")
        batch.drop_column("hash_version")
        batch.drop_column("external_id_digest")

    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("created_at")
        batch.drop_column("version")
        batch.drop_column("budget_reserved_microunits")
        batch.drop_column("budget_reservation_id")
        batch.drop_column("last_error_code")
        batch.drop_column("cycle_attempts")
        batch.drop_column("attempts_total")

    with op.batch_alter_table("deliveries") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("created_at")
        batch.drop_column("version")
        batch.drop_column("schema_version")
        batch.drop_column("payload_sha256")
        batch.drop_column("payload_canonical_bytes")
        batch.drop_column("payload_snapshot")
        batch.drop_column("shared_fields")
        batch.drop_column("payload_policy")
        batch.drop_column("delivery_key")
        batch.drop_column("cycle_attempts")
        batch.drop_column("attempts_total")
        batch.drop_column("destination_revision")
        batch.drop_column("kind")

    with op.batch_alter_table("destinations") as batch:
        batch.drop_column("proof_ref")
        batch.drop_column("proof_expires_at")
        batch.drop_column("proof_verified_at")
        batch.drop_column("dedupe_retention_seconds")
        batch.drop_column("receiver_idempotency_capability")
        batch.drop_column("shared_fields")
        batch.drop_column("payload_policy")
        batch.drop_column("version")
        batch.drop_column("revision")

    op.drop_index("ix_browser_sessions_expires", table_name="browser_sessions")
    with op.batch_alter_table("browser_sessions") as batch:
        batch.drop_column("reauthenticated_at")
        batch.drop_column("revoked_at")
        batch.drop_column("last_seen_at")
        batch.drop_column("csrf_key_id")

    with op.batch_alter_table("sources") as batch:
        batch.drop_column("version")
        batch.drop_column("hmac_current_kid")
        batch.drop_column("hmac_secret_ref")
        batch.drop_column("name")

    with op.batch_alter_table("users") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("version")
