"""SQLite transactions own state changes, policy revisions and the internal outbox."""

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .contracts import Decision, Intake, Policy
from .engine import classify, evaluate


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


def now():
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connection(write=True) as db:
            # One initial schema for a standalone sample; customer migrations live in the product.
            for statement in [
                """CREATE TABLE IF NOT EXISTS requests (
                    id TEXT PRIMARY KEY, external_id TEXT NOT NULL UNIQUE,
                    digest TEXT NOT NULL, subject TEXT NOT NULL, message TEXT NOT NULL,
                    category TEXT NOT NULL, priority TEXT NOT NULL, score REAL NOT NULL,
                    explanation TEXT NOT NULL, state TEXT NOT NULL, version INTEGER NOT NULL,
                    approval_mode TEXT, policy_revision INTEGER, created_at TEXT NOT NULL)""",
                """CREATE TABLE IF NOT EXISTS deliveries (
                    id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE REFERENCES requests(id),
                    payload TEXT NOT NULL, recorded_at TEXT NOT NULL)""",
                """CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT REFERENCES requests(id),
                    kind TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL)""",
                """CREATE TABLE IF NOT EXISTS policy (
                    id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL,
                    draft TEXT NOT NULL, active TEXT, active_revision INTEGER,
                    preview_actor TEXT, preview_version INTEGER, preview_at REAL)""",
                """CREATE TABLE IF NOT EXISTS policy_history (
                    revision INTEGER PRIMARY KEY, document TEXT NOT NULL, created_at TEXT NOT NULL)""",
            ]:
                db.execute(statement)
            db.execute(
                "INSERT OR IGNORE INTO policy(id,version,draft) VALUES(1,0,?)",
                (Policy().model_dump_json(),),
            )

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except Exception:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def event(db, request_id, kind, detail):
        db.execute(
            "INSERT INTO events(request_id,kind,detail,created_at) VALUES(?,?,?,?)",
            (request_id, kind, detail, now()),
        )

    @staticmethod
    def record_delivery(db, row, mode, revision=None):
        payload = json.dumps(
            {
                "request_id": row["id"],
                "category": row["category"],
                "priority": row["priority"],
                "approval_mode": mode,
                "policy_revision": revision,
            },
            sort_keys=True,
        )
        db.execute(
            "INSERT INTO deliveries VALUES(?,?,?,?)",
            (str(uuid.uuid4()), row["id"], payload, now()),
        )
        db.execute(
            "UPDATE requests SET state='COMPLETED',approval_mode=?,policy_revision=?,version=version+1 WHERE id=?",
            (mode, revision, row["id"]),
        )
        Store.event(db, row["id"], "DELIVERY_RECORDED", "Internal record only; no network send.")

    def create(self, payload: Intake):
        digest = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
        result = classify(payload.subject, payload.message)
        with self.connection(write=True) as db:
            old = db.execute(
                "SELECT * FROM requests WHERE external_id=?", (payload.external_id,)
            ).fetchone()
            if old:
                if old["digest"] != digest:
                    raise Conflict("This external ID already belongs to a different payload.")
                request_id, replay = old["id"], True
            else:
                request_id, replay = str(uuid.uuid4()), False
                db.execute(
                    "INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,0,NULL,NULL,?)",
                    (
                        request_id,
                        payload.external_id,
                        digest,
                        payload.subject,
                        payload.message,
                        result.category,
                        result.priority,
                        result.score,
                        result.explanation,
                        "PENDING_REVIEW",
                        now(),
                    ),
                )
                self.event(db, request_id, "REQUEST_CLASSIFIED", result.explanation)
                policy = db.execute("SELECT * FROM policy WHERE id=1").fetchone()
                if policy["active"]:
                    decision = evaluate(
                        Policy.model_validate_json(policy["active"]),
                        payload.subject,
                        payload.message,
                        result,
                    )
                    self.event(db, request_id, "POLICY_EVALUATED", decision["reason"])
                    if decision["action"] == "auto_approve":
                        row = db.execute(
                            "SELECT * FROM requests WHERE id=?", (request_id,)
                        ).fetchone()
                        self.event(
                            db,
                            request_id,
                            "POLICY_APPROVED",
                            f"Policy revision {policy['active_revision']}.",
                        )
                        self.record_delivery(db, row, "policy", policy["active_revision"])
        return {"request": self.detail(request_id), "replayed": replay}

    def detail(self, request_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            if not row:
                raise Missing("Request not found.")
            result = dict(row)
            result.pop("digest")
            delivery = db.execute(
                "SELECT * FROM deliveries WHERE request_id=?", (request_id,)
            ).fetchone()
            result["delivery"] = dict(delivery) if delivery else None
            result["events"] = [
                dict(e)
                for e in db.execute(
                    "SELECT * FROM events WHERE request_id=? ORDER BY id", (request_id,)
                )
            ]
            return result

    def decide(self, request_id: str, decision: Decision):
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            if not row:
                raise Missing("Request not found.")
            if row["version"] != decision.expected_version or row["state"] != "PENDING_REVIEW":
                raise Conflict("This request changed. Refresh before making a new decision.")
            db.execute(
                "UPDATE requests SET category=?,priority=? WHERE id=?",
                (decision.category, decision.priority, request_id),
            )
            self.event(
                db,
                request_id,
                "HUMAN_APPROVED" if decision.action == "approve" else "HUMAN_REJECTED",
                decision.reason,
            )
            if decision.action == "approve":
                self.record_delivery(
                    db,
                    db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone(),
                    "human",
                )
            else:
                db.execute(
                    "UPDATE requests SET state='REJECTED',version=version+1 WHERE id=?",
                    (request_id,),
                )
        return self.detail(request_id)

    def listing(self, state=None, limit=50, offset=0):
        where, args = (" WHERE state=?", [state]) if state else ("", [])
        with self.connection() as db:
            total = db.execute("SELECT count(*) FROM requests" + where, args).fetchone()[0]
            rows = db.execute(
                "SELECT id,external_id,subject,category,priority,score,state,version,approval_mode,created_at FROM requests"
                + where
                + " ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
                [*args, limit, offset],
            )
            return {"items": [dict(row) for row in rows], "total": total}

    def overview(self):
        with self.connection() as db:
            counts = {
                row["state"]: row["n"]
                for row in db.execute("SELECT state,count(*) n FROM requests GROUP BY state")
            }
            counts["TOTAL"] = sum(counts.values())
            return counts

    def events(self):
        with self.connection() as db:
            return [
                dict(row) for row in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 100")
            ]

    def policy(self):
        with self.connection() as db:
            row = dict(db.execute("SELECT * FROM policy WHERE id=1").fetchone())
            return {
                "version": row["version"],
                "draft": json.loads(row["draft"]),
                "active": json.loads(row["active"]) if row["active"] else None,
                "active_revision": row["active_revision"],
                "history": [
                    dict(x)
                    for x in db.execute(
                        "SELECT revision,created_at FROM policy_history ORDER BY revision DESC LIMIT 20"
                    )
                ],
            }

    def save_policy(self, version, document):
        with self.connection(write=True) as db:
            changed = db.execute(
                "UPDATE policy SET draft=?,version=version+1,preview_actor=NULL,preview_version=NULL,preview_at=NULL WHERE id=1 AND version=?",
                (document.model_dump_json(), version),
            ).rowcount
            if not changed:
                raise Conflict("Policy changed. Refresh before saving.")
            self.event(db, None, "POLICY_DRAFT_SAVED", "Active policy remains unchanged.")
        return self.policy()

    def preview(self, version, sample, actor, timestamp):
        result = classify(sample.subject, sample.message)
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM policy WHERE id=1").fetchone()
            if row["version"] != version:
                raise Conflict("Policy changed. Save and preview the current draft.")
            decision = evaluate(
                Policy.model_validate_json(row["draft"]), sample.subject, sample.message, result
            )
            db.execute(
                "UPDATE policy SET preview_actor=?,preview_version=?,preview_at=? WHERE id=1",
                (actor, version, timestamp),
            )
        return {
            "classification": result.to_dict(),
            "decision": decision,
            "notice": "Preview only. No request, approval or delivery was created.",
        }

    def set_active(self, version, actor, timestamp, enabled):
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM policy WHERE id=1").fetchone()
            if row["version"] != version:
                raise Conflict("Policy changed. Refresh before continuing.")
            if enabled:
                if (
                    row["preview_actor"] != actor
                    or row["preview_version"] != version
                    or not row["preview_at"]
                    or timestamp - row["preview_at"] > 1800
                ):
                    raise Conflict("Preview this saved draft in this session before activation.")
                revision = db.execute(
                    "SELECT coalesce(max(revision),0)+1 FROM policy_history"
                ).fetchone()[0]
                db.execute(
                    "INSERT INTO policy_history VALUES(?,?,?)", (revision, row["draft"], now())
                )
                db.execute(
                    "UPDATE policy SET active=draft,active_revision=?,version=version+1,preview_actor=NULL WHERE id=1",
                    (revision,),
                )
            else:
                db.execute(
                    "UPDATE policy SET active=NULL,active_revision=NULL,version=version+1,preview_actor=NULL WHERE id=1"
                )
            self.event(
                db,
                None,
                "POLICY_ACTIVATED" if enabled else "POLICY_PAUSED",
                "Applies to new requests only.",
            )
        return self.policy()
