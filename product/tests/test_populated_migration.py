"""Upgrade populated historical schemas without inventing outbound approval evidence."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, Table, select

from airr.db import make_engine


@pytest.mark.parametrize("revision", ["b36201fa19ac", "b214da91f6c0", "d4821a99ef01"])
def test_populated_upgrade_preserves_content_and_quarantines_legacy_webhooks(
    tmp_path, monkeypatch, revision
):
    url = f"sqlite+pysqlite:///{tmp_path / 'historical.sqlite'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("AIRR_DEDUPE_KEY", "synthetic-persistent-key-for-migration-tests")
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(config, revision)
    engine = make_engine(url)
    metadata = MetaData()
    requests = Table("requests", metadata, autoload_with=engine)
    deliveries = Table("deliveries", metadata, autoload_with=engine)
    sources = Table("sources", metadata, autoload_with=engine)
    now = datetime.now(UTC)
    with engine.begin() as db:
        if not db.execute(select(sources.c.id).where(sources.c.id == "default")).first():
            db.execute(
                sources.insert().values(
                    id="default", key_digest="0" * 64, enabled=True, created_at=now, updated_at=now
                )
            )
        db.execute(
            requests.insert().values(
                id="historical",
                source_id="default",
                external_id="legacy-id",
                payload_hash="a" * 64,
                subject="Original",
                message="Original content",
                status="APPROVED",
                version=1,
                created_at=now,
                updated_at=now,
            )
        )
        db.execute(
            deliveries.insert().values(
                id="historical-delivery",
                request_id="historical",
                destination="webhook",
                status="PENDING",
                attempts=2,
            )
        )
    engine.dispose()
    command.upgrade(config, "head")
    engine = make_engine(url)
    try:
        metadata = MetaData()
        requests = Table("requests", metadata, autoload_with=engine)
        deliveries = Table("deliveries", metadata, autoload_with=engine)
        with engine.connect() as db:
            request = db.execute(select(requests)).mappings().one()
            delivery = db.execute(select(deliveries)).mappings().one()
            assert request["subject"] == "Original" and request["message"] == "Original content"
            assert request["status"] == "DELIVERY_UNKNOWN"
            assert request["external_id_digest"] and request["approved_by"] is None
            assert delivery["status"] == "UNKNOWN" and delivery["attempts_total"] == 2
            assert delivery["blocked_reason"] == "LEGACY_APPROVAL_REVIEW"
            assert delivery["payload_canonical_bytes"] is None
    finally:
        engine.dispose()
