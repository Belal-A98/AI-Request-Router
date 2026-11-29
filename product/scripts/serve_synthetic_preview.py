"""Loopback-only disposable browser acceptance instance. Never a production entrypoint."""

import argparse
import json
import os
import secrets
import threading
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config

from airr.app import create_app
from airr.config import Settings
from airr.db import make_engine, make_session_factory
from airr.modules.auth.service import create_user
from airr.modules.classification.worker import process_classification_once
from airr.modules.delivery.worker import process_delivery_once
from airr.modules.health.heartbeat import Heartbeat
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True, type=Path)
    parser.add_argument("--port", type=int, default=18765)
    args = parser.parse_args()
    state = args.state_dir.resolve()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    credential_file = state / "preview-credentials.json"
    if credential_file.exists():
        raise SystemExit(
            "Use a new empty state directory; existing preview credentials are preserved"
        )
    product = Path(__file__).resolve().parents[1]
    db_url = "sqlite+pysqlite:///" + (state / "preview.sqlite").as_posix()
    os.environ["DATABASE_URL"] = db_url
    os.environ["AIRR_BUILD_SHA"] = os.environ.get("AIRR_BUILD_SHA", "LOCAL-REVIEW")
    command.upgrade(Config(str(product / "alembic.ini")), "head")
    settings = Settings(
        source_key=secrets.token_urlsafe(32),
        reviewer_key=secrets.token_urlsafe(32),
        db_url=db_url,
        environment="test",
        cookie_secure=False,
    )
    engine = make_engine(db_url)
    sf = make_session_factory(engine)
    password = secrets.token_urlsafe(24)
    with sf.begin() as db:
        create_user(db, "admin@preview.invalid", password, "admin")
        create_user(db, "reviewer@preview.invalid", password, "reviewer")
        create_user(db, "policy-admin@preview.invalid", password, "admin")
        create_user(db, "profiles-admin@preview.invalid", password, "admin")
        create_user(db, "intake-admin@preview.invalid", password, "admin")
    credential_file.write_text(
        json.dumps(
            {
                "email": "admin@preview.invalid",
                "password": password,
                "url": f"http://127.0.0.1:{args.port}/app",
            }
        ),
        encoding="utf-8",
    )
    credential_file.chmod(0o600)
    samples = [
        {"subject": "Invoice copy", "message": "Please send invoice 1001."},
        {"subject": "Login error", "message": "A login error prevents access."},
        {"subject": "Pricing quote", "message": "Please send pricing for our team."},
        {"subject": "Refund invoice", "message": "Please refund invoice 1002."},
    ]
    for number, sample in enumerate(samples):
        create_request(
            sf,
            Intake(external_id=f"preview-{number}", **sample),
            dedupe_key=settings.dedupe_key,
        )
        process_classification_once(sf, settings)
    stopping = threading.Event()

    def work():
        with Heartbeat(sf, "classifier"), Heartbeat(sf, "delivery"):
            while not stopping.is_set():
                process_classification_once(sf, settings)
                process_delivery_once(sf, settings=settings)
                stopping.wait(1)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    try:
        uvicorn.run(create_app(settings, sf), host="127.0.0.1", port=args.port)
    finally:
        stopping.set()
        thread.join(timeout=5)
        engine.dispose()


if __name__ == "__main__":
    main()
