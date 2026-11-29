"""Generate browser contracts without accessing live databases or secrets."""

import json
from pathlib import Path

from airr.app import create_app
from airr.config import Settings

settings = Settings(
    source_key="synthetic-contract-source-not-production",
    reviewer_key="synthetic-contract-review-not-production",
    db_url="sqlite://",
    environment="test",
)
target = Path(__file__).resolve().parents[1] / "frontend" / "openapi.json"
target.write_text(json.dumps(create_app(settings).openapi(), indent=2) + "\n", encoding="utf-8")
