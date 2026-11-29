"""Consistent snapshots and guarded restore verification; never restore over a live DB."""

import argparse
import hashlib
import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


def connection_environment(url):
    value = make_url(url)
    result = dict(
        os.environ,
        PGHOST=value.host or "",
        PGPORT=str(value.port or 5432),
        PGUSER=value.username or "",
        PGPASSWORD=value.password or "",
        PGDATABASE=value.database or "",
    )
    return value, result


def connect(url):
    return psycopg.connect(
        url.replace("postgresql+psycopg://", "postgresql://", 1), autocommit=True
    )


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def backup(url, path):
    path = Path(path).resolve()
    if path.exists():
        raise ValueError("Backup output already exists; never overwrite a previous backup")
    path.parent.mkdir(parents=True, exist_ok=True)
    value, env = connection_environment(url)
    started = time.perf_counter()
    with connect(url) as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
        tables = [
            row[0]
            for row in db.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
            )
        ]
        counts = {
            name: db.execute(
                sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(name))
            ).fetchone()[0]
            for name in tables
        }
        revision = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        subprocess.run(
            [
                os.environ.get("AIRR_PG_DUMP_BIN", "pg_dump"),
                "--format=custom",
                "--no-owner",
                "--snapshot",
                snapshot,
                "--file",
                str(path),
            ],
            env=env,
            check=True,
            capture_output=True,
        )
        path.chmod(0o600)
    manifest = {
        "schema_revision": revision,
        "row_counts": counts,
        "checksum": checksum(path),
        "snapshot_at": datetime.now(UTC).isoformat(),
        "backup_seconds": time.perf_counter() - started,
    }
    path.with_suffix(path.suffix + ".manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def restore_check(source_url, target_url, dump, receipt):
    source = make_url(source_url)
    target, env = connection_environment(target_url)
    if (
        not target.database
        or not target.database.startswith("airr_restore_")
        or target.database == source.database
    ):
        raise ValueError("Restore target must be a separate disposable airr_restore_* database")
    dump = Path(dump).resolve()
    manifest = json.loads(
        dump.with_suffix(dump.suffix + ".manifest.json").read_text(encoding="utf-8")
    )
    if checksum(dump) != manifest["checksum"]:
        raise ValueError("Backup checksum mismatch")
    with connect(target_url) as db:
        if db.execute("SELECT 1 FROM pg_tables WHERE schemaname='public' LIMIT 1").fetchone():
            raise ValueError("Restore target is not empty; refusing to overwrite")
    started = time.perf_counter()
    subprocess.run(
        [
            os.environ.get("AIRR_PG_RESTORE_BIN", "pg_restore"),
            "--no-owner",
            "--no-privileges",
            "--exit-on-error",
            "--dbname",
            target.database,
            str(dump),
        ],
        env=env,
        check=True,
        capture_output=True,
    )
    with connect(target_url) as db:
        counts = {
            name: db.execute(
                sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(name))
            ).fetchone()[0]
            for name in manifest["row_counts"]
        }
        revision = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        if counts != manifest["row_counts"] or revision != manifest["schema_revision"]:
            raise ValueError("Restored schema or row counts do not match the snapshot")
    result = {
        **manifest,
        "status": "RESTORE_VERIFIED",
        "restored_at": datetime.now(UTC).isoformat(),
        "restore_seconds": time.perf_counter() - started,
    }
    Path(receipt).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore-check"])
    parser.add_argument("--dump", required=True)
    parser.add_argument("--receipt")
    args = parser.parse_args()
    try:
        if args.action == "backup":
            backup(os.environ["DATABASE_URL"], args.dump)
        else:
            if not args.receipt:
                raise ValueError("A receipt output path is required")
            restore_check(
                os.environ["DATABASE_URL"],
                os.environ["AIRR_RESTORE_DATABASE_URL"],
                args.dump,
                args.receipt,
            )
    except Exception:
        raise SystemExit(
            "Backup or restore verification failed; no receipt of success was issued"
        ) from None
    print("Backup operation completed; secrets and database contents are not printed.")


if __name__ == "__main__":
    main()
