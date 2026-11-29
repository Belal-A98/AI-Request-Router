"""Add PostgreSQL text search index on requests without requiring extension superuser rights.

Revision ID: m7c5d9e0f122
Revises: l6b4c8d9e011
"""

import sqlalchemy as sa
from alembic import op

revision = "m7c5d9e0f122"
down_revision = "l6b4c8d9e011"
branch_labels = depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_requests_search_fts ON requests "
                "USING gin (to_tsvector('simple', coalesce(external_id, '') || ' ' || "
                "coalesce(subject, '') || ' ' || coalesce(message, '')))"
            )
        )
        bind.execute(
            sa.text(
                """
                DO $$
                BEGIN
                  CREATE EXTENSION IF NOT EXISTS pg_trgm;
                  CREATE INDEX IF NOT EXISTS ix_requests_subject_trgm ON requests USING gin (subject gin_trgm_ops);
                  CREATE INDEX IF NOT EXISTS ix_requests_ext_trgm ON requests USING gin (external_id gin_trgm_ops);
                  CREATE INDEX IF NOT EXISTS ix_requests_msg_trgm ON requests USING gin (message gin_trgm_ops);
                EXCEPTION WHEN insufficient_privilege OR undefined_file OR feature_not_supported THEN
                  NULL;
                END $$;
                """
            )
        )


def downgrade() -> None:
    raise RuntimeError(
        "Destructive downgrade is disabled; use a tested forward fix or isolated backup restore"
    )
