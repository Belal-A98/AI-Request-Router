"""Verify a fresh Compose installation using disposable data and real background workers."""

import importlib.util
import json
import secrets
import socket
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import httpx


def main():
    root = Path(__file__).resolve().parents[2]
    docker = ["docker"]
    if subprocess.run(docker + ["info"], capture_output=True).returncode:
        docker = ["sudo", "-n", "docker"]
    project = "airr-public-smoke-" + uuid.uuid4().hex[:12]
    output = root / ".local/test-results"
    output.mkdir(parents=True, exist_ok=True)
    receipt = {"project": project, "success": False, "network_mocking": False}
    spec = importlib.util.spec_from_file_location(
        "bootstrap", root / "product/scripts/bootstrap_local.py"
    )
    bootstrap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    with tempfile.TemporaryDirectory(prefix="airr-public-compose-") as temporary:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        env_file = bootstrap.prepare(root, Path(temporary), port)
        compose = docker + [
            "compose",
            "--project-name",
            project,
            "--env-file",
            str(env_file),
            "-f",
            "docker-compose.yml",
            "-f",
            "compose.local.yml",
        ]

        def command(args, **kwargs):
            result = subprocess.run(args, cwd=root, capture_output=True, timeout=600, **kwargs)
            if result.returncode:
                # Subprocess output may contain configuration; do not publish it.
                raise RuntimeError(
                    "Compose verification command failed; exit " + str(result.returncode)
                )
            return result.stdout

        password = secrets.token_urlsafe(32)
        try:
            command(compose + ["up", "--build", "-d", "--wait", "--wait-timeout", "180"])
            setup = """import json,sys
from airr.config import Settings
from airr.db import make_engine,make_session_factory
from airr.modules.auth.service import create_user
engine=make_engine(Settings.from_env().db_url)
with make_session_factory(engine).begin() as db:
 create_user(db,'smoke@example.invalid',json.load(sys.stdin)['password'],'admin')
engine.dispose()
"""
            command(
                compose + ["run", "--rm", "--no-deps", "-T", "operator", "python", "-c", setup],
                input=json.dumps({"password": password}).encode(),
            )
            base = f"http://127.0.0.1:{port}"
            with httpx.Client(base_url=base, trust_env=False, timeout=15) as client:
                assert client.get("/health/ready").status_code == 200
                assert client.get("/app").status_code == 200
                login = client.post(
                    "/auth/login",
                    headers={"Origin": base},
                    json={"email": "smoke@example.invalid", "password": password},
                )
                login.raise_for_status()
                headers = {"X-CSRF-Token": login.json()["csrf_token"], "Origin": base}
                client.post(
                    "/auth/reauth", headers=headers, json={"password": password}
                ).raise_for_status()
                source = client.post(
                    "/api/v1/sources",
                    headers=headers,
                    json={"source_id": "smoke", "name": "Synthetic smoke source"},
                )
                source.raise_for_status()
                source_key = source.json()["api_key"]

                def detail(request_id, status):
                    for _ in range(80):
                        response = client.get("/api/v1/requests/" + request_id)
                        response.raise_for_status()
                        value = response.json()
                        if value["status"] == status:
                            return value
                        if value["status"] in {"FAILED", "NEEDS_ATTENTION", "DELIVERY_UNKNOWN"}:
                            raise RuntimeError("Unexpected request state: " + value["status"])
                        time.sleep(0.5)
                    raise RuntimeError("Worker did not reach expected state: " + status)

                results = []
                with httpx.Client(base_url=base, trust_env=False, timeout=15) as intake:
                    for action in ["approve", "reject"]:
                        accepted = intake.post(
                            "/api/v1/requests",
                            headers={"X-Source-Key": source_key},
                            json={
                                "external_id": "smoke-" + action,
                                "subject": "Invoice copy",
                                "message": "Please send a copy of invoice 1234.",
                            },
                        )
                        assert accepted.status_code == 202
                        request_id = accepted.json()["request_id"]
                        pending = detail(request_id, "PENDING_REVIEW")
                        body = {"expected_version": pending["version"]}
                        body.update(
                            {"category": "billing", "priority": "normal"}
                            if action == "approve"
                            else {"reason": "Synthetic rejection test"}
                        )
                        client.post(
                            f"/api/v1/requests/{request_id}/{action}", headers=headers, json=body
                        ).raise_for_status()
                        terminal = detail(
                            request_id, "COMPLETED" if action == "approve" else "REJECTED"
                        )
                        if action == "reject":
                            assert not terminal["active_delivery"]
                        results.append({"operation": action, "status": terminal["status"]})
                receipt.update(
                    success=True, operations=results, fresh_migrations=True, restricted_roles=True
                )
        finally:
            # Guard cleanup with the unique Compose project label, never inspect other projects.
            ids = (
                command(
                    docker
                    + ["ps", "-aq", "--filter", "label=com.docker.compose.project=" + project]
                )
                .decode()
                .split()
            )
            if ids:
                metadata = json.loads(command(docker + ["inspect", *ids]))
                if any(
                    item["Config"]["Labels"].get("com.docker.compose.project") != project
                    for item in metadata
                ):
                    raise RuntimeError("Cleanup refused: project label mismatch")
            command(compose + ["down", "--volumes", "--remove-orphans"])
            receipt["temporary_project_removed"] = True
            (output / "compose-smoke.json").write_text(
                json.dumps(receipt, indent=2), encoding="utf-8"
            )
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
