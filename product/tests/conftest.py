"""Reusable isolated SQLite fixtures for public regression tests."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from airr.app import create_app
from airr.config import Settings
from airr.db import Base, make_engine, make_session_factory
from airr.modules.auth.service import create_user
from airr.modules.health.router import SCHEMA_HEAD


@pytest.fixture
def app(tmp_path):
    db_url = f"sqlite+pysqlite:///{tmp_path / 'requests.sqlite'}"
    engine = make_engine(db_url)
    Base.metadata.create_all(engine)
    # Unit fixtures build ORM metadata; migration acceptance is tested separately.
    with engine.begin() as db:
        db.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)"))
        db.execute(text("INSERT INTO alembic_version VALUES (:head)"), {"head": SCHEMA_HEAD})
    session_factory = make_session_factory(engine)
    settings = Settings(
        source_key="public-test-source-key-0123456789",
        reviewer_key="public-test-reviewer-key-9876543210",
        webhook_secret="public-test-webhook-secret-0123456789",
        db_url=db_url,
        environment="test",
        cookie_secure=False,
    )
    application = create_app(settings, session_factory)
    application.state.test_sf = session_factory
    try:
        yield application
    finally:
        engine.dispose()


@pytest.fixture
def client(app):
    with TestClient(app, headers={"Origin": "http://testserver"}) as test_client:
        yield test_client


@pytest.fixture
def source_headers(app):
    return {"X-Source-Key": app.state.settings.source_key}


@pytest.fixture
def reviewer_headers(app, client):
    with app.state.test_sf.begin() as db:
        create_user(db, "reviewer@example.invalid", "SyntheticPassword123!", "reviewer")
    response = client.post(
        "/auth/login",
        json={"email": "reviewer@example.invalid", "password": "SyntheticPassword123!"},
    )
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json()["csrf_token"]}


@pytest.fixture
def payload():
    return {
        "external_id": "demo-001",
        "subject": "Invoice request",
        "message": "Please send my invoice.",
    }
