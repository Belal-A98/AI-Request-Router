"""Independent per-process heartbeat; it continues while the work queue is empty."""

import os
import threading
import uuid

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ...core.transactions import database_now
from .models import WorkerHeartbeat


class Heartbeat:
    def __init__(self, sf, kind):
        self.sf, self.kind = sf, kind
        self.identity = str(uuid.uuid4())
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def pulse(self):
        with self.sf.begin() as db:
            insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
            now = database_now(db)
            db.execute(
                insert(WorkerHeartbeat)
                .values(
                    worker_instance_id=self.identity,
                    kind=self.kind,
                    build_sha=os.environ.get("AIRR_BUILD_SHA", "UNKNOWN"),
                    last_seen_at=now,
                )
                .on_conflict_do_update(
                    index_elements=[WorkerHeartbeat.worker_instance_id], set_={"last_seen_at": now}
                )
            )

    def _run(self):
        while not self.stop.is_set():
            try:
                self.pulse()
            except Exception:
                # Status becomes stale; never replace an absent heartbeat with a success claim.
                pass
            self.stop.wait(15)

    def __enter__(self):
        self.pulse()
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join(timeout=5)
