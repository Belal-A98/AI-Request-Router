"""Create independent local-only configuration once, without printing credentials."""

import argparse
import json
import os
import secrets
import subprocess
from pathlib import Path
from urllib.parse import quote


def prepare(root: Path, state: Path, port: int = 8080) -> Path:
    if not 1024 <= port <= 65535:
        raise ValueError("Choose a local port between 1024 and 65535")
    state = state.resolve()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    env_file = state / "local.env"
    if env_file.exists():
        if not env_file.is_file() or env_file.is_symlink():
            raise ValueError("Configuration must be a regular file")
        return env_file
    # Only sanitized health receipts live here; the app's different UID needs read access.
    (state / "receipts").mkdir(exist_ok=True, mode=0o755)
    values = {
        name: secrets.token_urlsafe(48)
        for name in [
            "AIRR_DB_PASSWORD",
            "AIRR_API_DB_PASSWORD",
            "AIRR_WORKER_DB_PASSWORD",
            "AIRR_RETENTION_DB_PASSWORD",
            "AIRR_SOURCE_KEY",
            "AIRR_REVIEWER_KEY",
            "AIRR_PROTECTION_KEY",
            "AIRR_CURSOR_KEY",
            "AIRR_DEDUPE_KEY",
            "AIRR_WEBHOOK_SECRET",
        ]
    }
    values["AIRR_CSRF_KEYS_JSON"] = json.dumps({"k1": secrets.token_urlsafe(48)})
    for role, variable in [
        ("airr", "DATABASE_URL"),
        ("airr_api", "AIRR_API_DATABASE_URL"),
        ("airr_worker", "AIRR_WORKER_DATABASE_URL"),
    ]:
        key = {
            "airr": "AIRR_DB_PASSWORD",
            "airr_api": "AIRR_API_DB_PASSWORD",
            "airr_worker": "AIRR_WORKER_DB_PASSWORD",
        }[role]
        values[variable] = f"postgresql+psycopg://{role}:{quote(values[key], safe='')}@db:5432/airr"
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    values.update(
        AIRR_BUILD_SHA=sha,
        AIRR_PORT=str(port),
        AIRR_DB_USER="airr",
        AIRR_DB_NAME="airr",
        AIRR_RECEIPT_DIR=(state / "receipts").as_posix(),
        AIRR_CLASSIFIER_MODE="rules",
        AIRR_ENABLE_EXTERNAL_DELIVERY="false",
        AIRR_DESTINATION_HOSTS="",
        AIRR_DESTINATION_SECRETS_JSON="{}",
        AIRR_WEBHOOK_SOURCE_KEYS_JSON="{}",
        AIRR_CSRF_KEY_ID="k1",
        AIRR_LLM_BASE_URL="https://api.openai.com/v1",
        AIRR_LLM_MODEL="",
    )
    fd = os.open(env_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
        output.write("# Local-only configuration. Never commit this file.\n")
        for key, value in values.items():
            output.write(f"{key}={value}\n")
    return env_file


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=root / ".local")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    result = prepare(root, args.state_dir, args.port)
    print(f"Local configuration ready: {result}")
    print("Existing configuration is preserved. No credentials are printed.")
