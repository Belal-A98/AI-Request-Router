"""Run public tests against an isolated PG17 container and remove only that container."""

import argparse
import os
import secrets
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    docker = ["docker"]
    if subprocess.run(
        docker + ["info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode:
        docker = ["sudo", "-n", "docker"]
    name = "airr-public-tests-" + uuid.uuid4().hex[:12]
    environment = dict(os.environ, POSTGRES_PASSWORD=secrets.token_hex(32))
    report = (args.report or root / ".local/test-results/postgres.xml").resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    created = False
    status = 1
    with tempfile.TemporaryDirectory(prefix="airr-public-pg-") as temporary:
        workspace = Path(temporary)
        try:
            subprocess.run(
                docker
                + [
                    "run",
                    "-d",
                    "--name",
                    name,
                    "--label",
                    "airr.public-test=true",
                    "-p",
                    "127.0.0.1::5432",
                    "--tmpfs",
                    "/var/lib/postgresql/data:rw,size=512m",
                    "--mount",
                    f"type=bind,source={workspace},target={workspace}",
                    "-e",
                    "POSTGRES_USER=airr_test",
                    "--env-file",
                    "/dev/stdin",
                    "-e",
                    "POSTGRES_DB=airr_test",
                    "postgres:17-alpine",
                ],
                input="POSTGRES_PASSWORD=" + environment["POSTGRES_PASSWORD"] + "\n",
                text=True,
                check=True,
                stdout=subprocess.DEVNULL,
            )
            created = True
            for _ in range(120):
                if (
                    subprocess.run(
                        docker + ["exec", name, "pg_isready", "-U", "airr_test"],
                        capture_output=True,
                    ).returncode
                    == 0
                ):
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError("Temporary PostgreSQL did not become ready")
            port = (
                subprocess.check_output(docker + ["port", name, "5432"], text=True)
                .strip()
                .rsplit(":", 1)[1]
            )
            env = dict(
                os.environ,
                PYTHONPATH=str(root / "product/src"),
                AIRR_ALLOW_TEST_DB_RESET="yes",
                AIRR_PG_TEST_URL=f"postgresql+psycopg://airr_test:{environment['POSTGRES_PASSWORD']}@127.0.0.1:{port}/airr_test",
            )
            env.pop("DATABASE_URL", None)
            for program in ["pg_dump", "pg_restore"]:
                wrapper = workspace / program
                wrapper.write_text(
                    f"#!{sys.executable}\nimport os,subprocess,sys,tempfile\n"
                    f"args={docker!r}+['exec','--user',str(os.getuid()),'-i','-e','PGHOST=127.0.0.1','-e','PGPORT=5432']\n"
                    "with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8') as f:\n"
                    " for key in ['PGUSER','PGPASSWORD','PGDATABASE']:\n"
                    "  if key in os.environ:f.write(key+'='+os.environ[key]+'\\n')\n"
                    " f.flush()\n"
                    f" sys.exit(subprocess.call(args+['--env-file',f.name,{name!r},{program!r}]+sys.argv[1:]))\n",
                    encoding="utf-8",
                )
                wrapper.chmod(0o700)
                env["AIRR_" + program.upper() + "_BIN"] = str(wrapper)
            status = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "product/tests",
                    "-q",
                    "--tb=short",
                    "--basetemp=" + str(workspace / "pytest"),
                    "--junitxml=" + str(report),
                ],
                cwd=root,
                env=env,
            ).returncode
        finally:
            if created:
                removed = (
                    subprocess.run(
                        docker + ["rm", "-f", "-v", name], capture_output=True
                    ).returncode
                    == 0
                )
                if not removed:
                    raise RuntimeError("Could not remove the temporary test container: " + name)
                print("Temporary test PostgreSQL removed.", flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
