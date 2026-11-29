"""Host-side Docker maintenance; secrets are read in memory and never logged.

Run with the product virtualenv. Uses the running API container's Compose labels,
so private overrides, networks and credentials stay outside the buyer's source.
"""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


def docker(*args, **kwargs):
    return subprocess.run(
        ["sudo", "-n", "docker", *args], check=True, capture_output=True, **kwargs
    ).stdout


def private_write(path, content, mode=0o600):
    path = Path(path)
    if path.exists():
        path.with_suffix(path.suffix + ".bak").write_bytes(path.read_bytes())
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w") as output:
        output.write(content)


def deployment(api_name, state):
    api = json.loads(docker("inspect", api_name))[0]
    labels = api["Config"]["Labels"]
    compose = [
        "compose",
        "--project-directory",
        labels["com.docker.compose.project.working_dir"],
        "--env-file",
        str(state / ".env"),
        "-p",
        labels["com.docker.compose.project"],
    ]
    for file in labels["com.docker.compose.project.config_files"].split(","):
        compose.extend(["-f", file])
    config = json.loads(docker(*compose, "config", "--format", "json"))
    db_name = config["name"] + "-db-1"
    meta = json.loads(docker("inspect", db_name))[0]
    ip = next(iter(meta["NetworkSettings"]["Networks"].values()))["IPAddress"]
    url = make_url(config["services"]["migrator"]["environment"]["DATABASE_URL"]).set(
        host=ip, port=5432
    )
    return api, config, db_name, url


def verify_backup(api_name, state):
    _, _, db_name, source = deployment(api_name, state)
    directory = state / "scheduled-backups" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    directory.mkdir(parents=True, mode=0o700)
    tools = directory / "tools"
    tools.mkdir(mode=0o700)
    # PG tools run in the existing PG17 container. Only the newly created dump is
    # writable; no host backup directory needs to be mounted in the container.
    for program in ("pg_dump", "pg_restore"):
        script = f"""#!{sys.executable}
import os,subprocess,sys
args=sys.argv[1:];out=None;inp=None
if {program!r}=='pg_dump':
 index=args.index('--file');target=args[index+1];del args[index:index+2]
 out=os.fdopen(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb')
else: inp=open(args.pop(),'rb')
command=['sudo','-n','docker','exec','-i','-e','PGHOST=127.0.0.1','-e','PGPORT=5432']
for key in ['PGUSER','PGPASSWORD','PGDATABASE']: command+=['-e',key+'='+os.environ.get(key,'')]
try: code=subprocess.call(command+[{db_name!r},{program!r}]+args,stdout=out,stdin=inp,stderr=subprocess.DEVNULL)
finally:
 if out:out.close()
 if inp:inp.close()
sys.exit(code)
"""
        path = tools / program
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700), "w") as output:
            output.write(script)
        os.environ["AIRR_" + program.upper() + "_BIN"] = str(path)
    spec = importlib.util.spec_from_file_location(
        "backup_utility", Path(__file__).with_name("backup_restore.py")
    )
    utility = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(utility)
    temporary = "airr_restore_maintenance_" + uuid.uuid4().hex[:12]
    target = source.set(database=temporary)
    receipts = state / "receipts"
    receipts.mkdir(exist_ok=True)
    receipt = receipts / "backup-receipt.json"
    created = False
    with psycopg.connect(
        source.set(database="postgres", drivername="postgresql").render_as_string(
            hide_password=False
        ),
        autocommit=True,
    ) as admin:
        try:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(temporary)))
            created = True
            dump = directory / "database.dump"
            utility.backup(source.render_as_string(hide_password=False), dump)
            if receipt.exists():
                private_write(directory / "previous-receipt.json", receipt.read_text())
            result = utility.restore_check(
                source.render_as_string(hide_password=False),
                target.render_as_string(hide_password=False),
                dump,
                directory / "verified-receipt.json",
            )
            private_write(receipt, json.dumps(result, indent=2) + "\n")
        finally:
            if created:
                assert (
                    temporary.startswith("airr_restore_maintenance_")
                    and temporary != source.database
                )
                admin.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(temporary))
                )
    return {
        "status": result["status"],
        "schema_revision": result["schema_revision"],
        "table_count": len(result["row_counts"]),
        "backup_path": str(directory),
        "temporary_database_removed": True,
    }


def retain(api_name, state, dry_run):
    api, config, _, _ = deployment(api_name, state)
    policy = json.loads((state / "retention-policy.json").read_text())
    if policy.get("terminal_text_retention_days") != 30 or not policy.get("approved"):
        raise ValueError("An approved 30-day policy is required")
    password = config["services"]["db-provisioner"]["environment"]["AIRR_RETENTION_DB_PASSWORD"]
    url = make_url(config["services"]["api"]["environment"]["DATABASE_URL"])
    url = url.set(username="airr_retention", password=password)
    program = """import sys,json
import airr.models
from airr.db import make_engine,make_session_factory
from airr.retention import purge_terminal
cfg=json.load(sys.stdin);engine=make_engine(cfg['url']);sf=make_session_factory(engine)
try:
 totals={'eligible':0,'purged':0,'dry_run':not cfg['apply'],'retention_days':30}
 for _ in range(10 if cfg['apply'] else 1):
  result=purge_terminal(sf,days=30,apply=cfg['apply'])
  totals['eligible']+=result['eligible'];totals['purged']+=result['purged']
  if not cfg['apply'] or result['purged']==0:break
 print(json.dumps(totals))
finally:engine.dispose()
"""
    payload = json.dumps(
        {"url": url.render_as_string(hide_password=False), "apply": not dry_run}
    ).encode()
    result = json.loads(docker("exec", "-i", api_name, "python", "-c", program, input=payload))
    result.update(
        profile="terminal-text-30d",
        image=api["Config"]["Image"],
        finished_at=datetime.now(UTC).isoformat(),
    )
    receipts = state / "receipts"
    receipts.mkdir(exist_ok=True)
    private_write(
        receipts / ("retention-last-dry-run.json" if dry_run else "retention-last-run.json"),
        json.dumps(result, indent=2) + "\n",
    )
    if not dry_run:
        # New public metadata only; the private execution receipt keeps mode 0600.
        health = {
            key: result[key]
            for key in ("dry_run", "retention_days", "eligible", "purged", "finished_at")
        }
        private_write(
            receipts / "retention-health.json", json.dumps(health, indent=2) + "\n", mode=0o644
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "retention"])
    parser.add_argument("--api-container", required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        result = (
            verify_backup(args.api_container, args.state_dir)
            if args.action == "backup"
            else retain(args.api_container, args.state_dir, args.dry_run)
        )
        print(json.dumps(result))
    except Exception:
        # Subprocess/connection exceptions may include connection credentials.
        raise SystemExit(
            "Maintenance failed; no success receipt issued. Check connectivity, role grants and the approved policy."
        ) from None


if __name__ == "__main__":
    main()
