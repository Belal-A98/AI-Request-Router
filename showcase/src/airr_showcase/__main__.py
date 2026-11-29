"""Run locally without putting a password in shell arguments or source."""

import getpass
import os
from pathlib import Path

import uvicorn

from .app import create_app

if __name__ == "__main__":
    password = os.environ.get("AIRR_SHOWCASE_PASSWORD") or getpass.getpass(
        "Choose a local demo password (12+ characters): "
    )
    path = Path(os.environ.get("AIRR_SHOWCASE_DB", ".local/airr-showcase.sqlite"))
    uvicorn.run(create_app(path, password), host="127.0.0.1", port=8080)
