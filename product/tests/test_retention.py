"""Erasure is terminal-only, preserves dedupe and respects legal hold and active jobs."""

from datetime import timedelta

import pytest
from sqlalchemy import update

from airr.core.identifiers import now_utc
from airr.core.problem import APIProblem
from airr.modules.jobs.models import Job
from airr.modules.requests.models import Request
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request
from airr.retention import purge_terminal


def test_terminal_purge_retains_tombstone_and_never_reopens_identifier(app):
    sf = app.state.test_sf
    payload = Intake(
        external_id="sensitive-identifier", subject="Sensitive subject", message="Sensitive body"
    )
    rid = create_request(sf, payload, dedupe_key=app.state.settings.dedupe_key)["request_id"]
    with sf.begin() as db:
        db.execute(update(Job).where(Job.request_id == rid).values(status="DONE"))
        db.execute(
            update(Request)
            .where(Request.id == rid)
            .values(status="REJECTED", updated_at=now_utc() - timedelta(days=31))
        )
    assert purge_terminal(sf)["eligible"] == 1
    assert purge_terminal(sf, apply=True)["purged"] == 1
    with sf() as db:
        row = db.get(Request, rid)
        assert row.message == "[redacted]" and row.external_id_digest and row.payload_hash
    with pytest.raises(APIProblem) as error:
        create_request(sf, payload, dedupe_key=app.state.settings.dedupe_key)
    assert error.value.code == "RETAINED_ID"


def test_legal_hold_and_active_work_block_erasure(app):
    sf = app.state.test_sf
    rid = create_request(
        sf,
        Intake(external_id="held", subject="Synthetic", message="Synthetic"),
        dedupe_key=app.state.settings.dedupe_key,
    )["request_id"]
    with sf.begin() as db:
        db.execute(
            update(Request)
            .where(Request.id == rid)
            .values(status="REJECTED", legal_hold=True, updated_at=now_utc() - timedelta(days=31))
        )
    assert purge_terminal(sf, apply=True)["purged"] == 0
