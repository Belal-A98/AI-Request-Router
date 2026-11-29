"""Install scoped user timers after explicit approval of the 30-day text policy."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.with_suffix(path.suffix + ".bak").write_bytes(path.read_bytes())
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as output:
        output.write(text)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--api-container", required=True)
    parser.add_argument("--unit-prefix", required=True)
    parser.add_argument("--approve-terminal-text-30d", action="store_true", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"airr-[a-z0-9-]+", args.unit_prefix):
        raise SystemExit("Use a unique airr-* unit prefix for this deployment")
    uid = os.getuid()
    env = dict(
        os.environ,
        XDG_RUNTIME_DIR=f"/run/user/{uid}",
        DBUS_SESSION_BUS_ADDRESS=f"unix:path=/run/user/{uid}/bus",
    )
    if (
        subprocess.check_output(
            ["loginctl", "show-user", str(uid), "-p", "Linger", "--value"], text=True
        ).strip()
        != "yes"
    ):
        raise SystemExit(
            "User linger must already be enabled; this script does not change permissions"
        )
    state = args.state_dir.resolve()
    if not (state / ".env").is_file():
        raise SystemExit("Private deployment environment file is missing")
    save(
        state / "retention-policy.json",
        json.dumps(
            {
                "approved": True,
                "terminal_text_retention_days": 30,
                "terminal_states": ["COMPLETED", "REJECTED", "CLOSED_UNRESOLVED"],
                "legal_holds": "preserved",
                "audit_and_dedupe": "preserved",
                "backup_retention": "separate; automatic backup pruning disabled",
                "schedule_timezone": "UTC",
            },
            indent=2,
        )
        + "\n",
    )
    envfile = state / ".env"
    existing = envfile.read_text()
    if re.search(r"(?m)^AIRR_RETENTION_PROFILE=", existing):
        updated = re.sub(
            r"(?m)^AIRR_RETENTION_PROFILE=.*$", "AIRR_RETENTION_PROFILE=terminal-text-30d", existing
        )
    else:
        updated = existing.rstrip() + "\nAIRR_RETENTION_PROFILE=terminal-text-30d\n"
    save(envfile, updated)
    units = Path.home() / ".config/systemd/user"
    maintenance = Path(__file__).resolve().with_name("maintenance.py")
    for action, hour in (("backup", "01"), ("retention", "02")):
        name = args.unit_prefix + "-" + action
        command = shlex.join(
            [
                sys.executable,
                str(maintenance),
                action,
                "--api-container",
                args.api_container,
                "--state-dir",
                str(state),
            ]
        )
        service = units / (name + ".service")
        timer = units / (name + ".timer")
        save(
            service,
            f"""[Unit]
Description=AIRR scoped {action} maintenance
ConditionPathExists={state}/.env

[Service]
Type=oneshot
UMask=0077
ExecStart={command}
TimeoutStartSec=900
""",
        )
        save(
            timer,
            f"""[Unit]
Description=Daily AIRR {action}

[Timer]
OnCalendar=*-*-* {hour}:00:00 UTC
RandomizedDelaySec=10m
Persistent=true
Unit={name}.service

[Install]
WantedBy=timers.target
""",
        )
        subprocess.run(
            ["systemd-analyze", "--user", "verify", str(service), str(timer)],
            env=env,
            check=True,
            capture_output=True,
        )
    subprocess.run(["systemctl", "--user", "daemon-reload"], env=env, check=True)
    subprocess.run(
        [
            "systemctl",
            "--user",
            "enable",
            "--now",
            args.unit_prefix + "-backup.timer",
            args.unit_prefix + "-retention.timer",
        ],
        env=env,
        check=True,
        capture_output=True,
    )
    print(
        json.dumps(
            {
                "uid": uid,
                "runtime_dir": env["XDG_RUNTIME_DIR"],
                "unit_prefix": args.unit_prefix,
                "approved_retention_days": 30,
                "requires_api_recreate_for_profile": True,
            }
        )
    )


if __name__ == "__main__":
    main()
