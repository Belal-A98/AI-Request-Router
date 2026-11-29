"""Opt-in real PostgreSQL contention tests; only a disposable local DB is accepted."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url

from airr.config import Settings
from airr.core.problem import APIProblem
from airr.db import Base, make_session_factory
from airr.modules.auth.models import User
from airr.modules.auth.service import create_user, disable_user
from airr.modules.classification.budget import reserve, settle
from airr.modules.classification.models import ProviderBudgetBucket
from airr.modules.health.router import SCHEMA_HEAD
from airr.modules.jobs.models import Job
from airr.modules.requests.models import Request
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request


@pytest.fixture
def pg():
    raw = os.environ.get("AIRR_PG_TEST_URL")
    if not raw:
        pytest.skip("A disposable local PostgreSQL test URL is required")
    url = make_url(raw)
    if url.host not in {"127.0.0.1", "localhost"} or url.database != "airr_test":
        pytest.fail("Only local disposable airr_test is permitted")
    schema = "safety_" + uuid.uuid4().hex
    admin = create_engine(url)
    with admin.begin() as db:
        db.execute(text("CREATE SCHEMA " + schema))
    engine = create_engine(url.update_query_dict({"options": "-csearch_path=" + schema}))
    Base.metadata.create_all(engine)
    with engine.begin() as db:
        db.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)"))
        db.execute(text("INSERT INTO alembic_version VALUES (:head)"), {"head": SCHEMA_HEAD})
    sf = make_session_factory(engine)
    settings = Settings(
        source_key="synthetic-postgres-source-key-123",
        reviewer_key="synthetic-postgres-reviewer-key-456",
        db_url=raw,
        environment="test",
        cookie_secure=False,
    )
    try:
        yield sf, settings
    finally:
        engine.dispose()
        with admin.begin() as db:
            db.execute(text("DROP SCHEMA " + schema + " CASCADE"))
        admin.dispose()


def test_twenty_concurrent_intakes_commit_one_request_and_job(pg):
    sf, settings = pg

    def accept(_):
        return create_request(
            sf,
            Intake(external_id="same", subject="Invoice", message="Synthetic"),
            dedupe_key=settings.dedupe_key,
        )["request_id"]

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(accept, range(20)))
    assert len(set(results)) == 1
    with sf() as db:
        assert (
            db.scalar(select(func.count(Request.id))) == db.scalar(select(func.count(Job.id))) == 1
        )


def test_concurrent_budget_reservations_never_overdraw(pg):
    sf, settings = pg
    settings = replace(
        settings, llm_daily_budget=500, llm_reservation=100, llm_price_reference="synthetic"
    )

    def attempt(_):
        from types import SimpleNamespace

        try:
            with sf.begin() as db:
                reservation = reserve(db, settings, SimpleNamespace())
                settle(db, reservation)
            return True
        except APIProblem:
            return False

    with ThreadPoolExecutor(max_workers=20) as pool:
        assert sum(pool.map(attempt, range(20))) == 5
    with sf() as db:
        bucket = db.scalar(select(ProviderBudgetBucket))
        assert bucket.used_microunits == 500 and bucket.reserved_microunits == 0


def test_last_admin_remains_enabled_under_cross_disable_race(pg):
    sf, _ = pg
    with sf.begin() as db:
        first = create_user(db, "one@example.invalid", "SyntheticPassword123!", "admin").id
        second = create_user(db, "two@example.invalid", "SyntheticPassword123!", "admin").id

    def disable(pair):
        try:
            disable_user(sf, pair[0], pair[1], expected_version=0)
            return True
        except APIProblem:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(disable, [(first, second), (second, first)])) == 1
    with sf() as db:
        assert (
            db.scalar(
                select(func.count(User.id)).where(User.enabled.is_(True), User.role == "admin")
            )
            == 1
        )
