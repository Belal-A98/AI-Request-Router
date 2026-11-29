"""Exercise an isolated synthetic UI instance and remove its credential/database directory."""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[2]
    output = root / ".local/test-results"
    output.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = dict(os.environ, PYTHONPATH=str(root / "product/src"))
    with tempfile.TemporaryDirectory(prefix="airr-public-browser-") as temp:
        credential = Path(temp) / "preview-credentials.json"
        env.update(
            AIRR_E2E_CREDENTIAL_FILE=str(credential),
            AIRR_E2E_URL=f"http://127.0.0.1:{port}",
            AIRR_PUBLIC_SCREENSHOT_DIR=str(output),
        )
        with (output / "browser-server.log").open("w") as log:
            server = subprocess.Popen(
                [
                    sys.executable,
                    "product/scripts/serve_synthetic_preview.py",
                    "--state-dir",
                    temp,
                    "--port",
                    str(port),
                ],
                cwd=root,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            password = ""
            try:
                for _ in range(120):
                    if server.poll() is not None:
                        raise RuntimeError(
                            "Synthetic browser server failed; inspect the local server log"
                        )
                    try:
                        if (
                            credential.exists()
                            and urllib.request.urlopen(
                                env["AIRR_E2E_URL"] + "/health/ready", timeout=1
                            ).status
                            == 200
                        ):
                            break
                    except Exception:
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("Synthetic browser server did not become ready")
                password = json.loads(credential.read_text())["password"]
                result = subprocess.run(
                    ["npx", "playwright", "test"],
                    cwd=root / "product/frontend",
                    env=env,
                    capture_output=True,
                    text=True,
                )
                print((result.stdout + result.stderr).replace(password, "[REDACTED]"), flush=True)
                return result.returncode
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
                if password:
                    for path in output.rglob("*"):
                        if path.is_file() and path.suffix in {".json", ".log", ".txt", ".md"}:
                            text = path.read_text(encoding="utf-8", errors="replace")
                            path.write_text(
                                re.sub(
                                    r"airr_src_[A-Za-z0-9_-]+",
                                    "[REDACTED]",
                                    text.replace(password, "[REDACTED]"),
                                ),
                                encoding="utf-8",
                            )


if __name__ == "__main__":
    raise SystemExit(main())
