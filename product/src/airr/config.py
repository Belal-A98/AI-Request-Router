"""Validated configuration; production secrets are supplied outside source control."""

import json
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    source_key: str = field(repr=False)
    reviewer_key: str = field(repr=False)
    db_url: str = field(repr=False)
    classifier_mode: str = "rules"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = field(default="", repr=False)
    llm_model: str = ""
    enable_external_delivery: bool = False
    webhook_secret: str | None = field(default=None, repr=False)
    webhook_source_keys: dict[str, str] = field(default_factory=dict, repr=False)
    cookie_secure: bool = True
    environment: str = "production"
    destination_secrets: dict[str, str] = field(default_factory=dict, repr=False)
    csrf_keys: dict[str, str] = field(default_factory=dict, repr=False)
    csrf_key_id: str = "k1"
    protection_key: str = field(default="", repr=False)
    cursor_key: str = field(default="", repr=False)
    dedupe_key: str = field(default="", repr=False)
    allowed_destination_hosts: tuple[str, ...] = ()
    llm_daily_budget: int = 0
    llm_reservation: int = 0
    llm_input_cost: int = 0
    llm_output_cost: int = 0
    llm_price_reference: str = ""

    def __post_init__(self):
        if self.environment in {"test", "local"}:
            # Explicit non-production profiles use separate development keys.
            for name in ("protection_key", "cursor_key", "dedupe_key"):
                if not getattr(self, name):
                    object.__setattr__(
                        self, name, "local-synthetic-" + name + "-key-not-for-production"
                    )
            if not self.csrf_keys:
                object.__setattr__(
                    self, "csrf_keys", {"k1": "local-synthetic-csrf-key-not-for-production"}
                )
        if self.csrf_key_id not in self.csrf_keys or any(
            len(v) < 32
            for v in [
                *self.csrf_keys.values(),
                self.protection_key,
                self.cursor_key,
                self.dedupe_key,
            ]
        ):
            raise ValueError("Independent CSRF, protection, cursor and dedupe keys are required")
        if (
            len(
                set(
                    [
                        *self.csrf_keys.values(),
                        self.protection_key,
                        self.cursor_key,
                        self.dedupe_key,
                        self.source_key,
                        self.reviewer_key,
                    ]
                )
            )
            != len(self.csrf_keys) + 5
        ):
            raise ValueError("Security keys must be independent")
        if any(
            v < 0
            for v in (
                self.llm_daily_budget,
                self.llm_reservation,
                self.llm_input_cost,
                self.llm_output_cost,
            )
        ):
            raise ValueError("AI budget and pricing must be nonnegative")
        if len(self.source_key) < 20 or len(self.reviewer_key) < 20:
            raise ValueError("Source and reviewer keys must be at least 20 characters")
        if self.source_key.startswith("REPLACE_") or self.reviewer_key.startswith("REPLACE_"):
            raise ValueError("Template keys are not usable secrets")
        if self.source_key == self.reviewer_key:
            raise ValueError("Source and reviewer keys must be distinct")
        if self.classifier_mode not in {"rules", "llm", "hybrid"}:
            raise ValueError("Unsupported classifier mode")
        if self.classifier_mode in {"llm", "hybrid"} and not self.llm_api_key:
            raise ValueError("LLM classifier requires configured API key")
        if self.classifier_mode in {"llm", "hybrid"}:
            provider = urlsplit(self.llm_base_url)
            if (
                not provider.hostname
                or provider.username
                or provider.password
                or provider.query
                or provider.fragment
            ):
                raise ValueError("Invalid provider endpoint")
            if self.environment == "production" and provider.scheme != "https":
                raise ValueError("Production provider endpoints require HTTPS")
        if self.environment not in {"production", "local", "test"}:
            raise ValueError("Invalid environment")
        if not self.cookie_secure and self.environment not in {"local", "test"}:
            raise ValueError("Insecure browser cookies are forbidden outside local/test")
        if not isinstance(self.enable_external_delivery, bool):
            raise ValueError("External delivery setting must be explicit")
        if not self.db_url.startswith(
            (
                "sqlite:",
                "sqlite+pysqlite:",
                "postgresql:",
                "postgresql+psycopg:",
                "postgresql+psycopg2:",
            )
        ):
            raise ValueError("Unsupported database URL")
        secrets = [
            self.source_key,
            self.reviewer_key,
            *self.csrf_keys.values(),
            self.protection_key,
            self.cursor_key,
            self.dedupe_key,
        ]
        if self.webhook_secret is not None:
            if len(self.webhook_secret) < 32 or self.webhook_secret.startswith("REPLACE_"):
                raise ValueError("Webhook key must be a generated secret of at least 32 characters")
            secrets.append(self.webhook_secret)
        if not isinstance(self.webhook_source_keys, dict):
            raise ValueError("Webhook source keys must be a dictionary")
        for source_id, secret in self.webhook_source_keys.items():
            if not isinstance(source_id, str) or not isinstance(secret, str):
                raise ValueError("Webhook source keys must map strings to strings")
            if not source_id or len(secret) < 32 or secret.startswith("REPLACE_"):
                raise ValueError("Invalid webhook source secret")
            secrets.append(secret)
        if not isinstance(self.destination_secrets, dict):
            raise ValueError("Destination secrets must be a dictionary")
        for destination_id, secret in self.destination_secrets.items():
            if not isinstance(destination_id, str) or not isinstance(secret, str):
                raise ValueError("Invalid destination signing secrets")
            if not destination_id or len(secret) < 32 or secret.startswith("REPLACE_"):
                raise ValueError("Invalid destination signing secret")
            secrets.append(secret)
        if len(secrets) != len(set(secrets)):
            raise ValueError("Every API and webhook secret must be independent")

    @classmethod
    def from_env(cls):
        mapping = json.loads(os.environ.get("AIRR_WEBHOOK_SOURCE_KEYS_JSON") or "{}")
        if not isinstance(mapping, dict):
            raise ValueError("AIRR_WEBHOOK_SOURCE_KEYS_JSON must be a JSON object")
        delivery_secrets = json.loads(os.environ.get("AIRR_DESTINATION_SECRETS_JSON") or "{}")
        if not isinstance(delivery_secrets, dict):
            raise ValueError("AIRR_DESTINATION_SECRETS_JSON must be an object")
        return cls(
            source_key=os.environ.get("AIRR_SOURCE_KEY", ""),
            reviewer_key=os.environ.get("AIRR_REVIEWER_KEY", ""),
            db_url=os.environ.get("DATABASE_URL", "sqlite+pysqlite:///./airr.sqlite"),
            classifier_mode=os.environ.get("AIRR_CLASSIFIER_MODE", "rules"),
            llm_base_url=os.environ.get("AIRR_LLM_BASE_URL", "https://api.openai.com/v1"),
            llm_api_key=os.environ.get("AIRR_LLM_API_KEY", ""),
            llm_model=os.environ.get("AIRR_LLM_MODEL", ""),
            enable_external_delivery=os.environ.get(
                "AIRR_ENABLE_EXTERNAL_DELIVERY", "false"
            ).lower()
            == "true",
            webhook_secret=os.environ.get("AIRR_WEBHOOK_SECRET") or None,
            webhook_source_keys=mapping,
            cookie_secure=os.environ.get("AIRR_COOKIE_SECURE", "true").lower() == "true",
            environment=os.environ.get("AIRR_ENV", "production"),
            destination_secrets=delivery_secrets,
            csrf_keys=json.loads(os.environ.get("AIRR_CSRF_KEYS_JSON") or "{}"),
            csrf_key_id=os.environ.get("AIRR_CSRF_KEY_ID", "k1"),
            protection_key=os.environ.get("AIRR_PROTECTION_KEY", ""),
            cursor_key=os.environ.get("AIRR_CURSOR_KEY", ""),
            dedupe_key=os.environ.get("AIRR_DEDUPE_KEY", ""),
            allowed_destination_hosts=tuple(
                x.strip().lower()
                for x in os.environ.get("AIRR_DESTINATION_HOSTS", "").split(",")
                if x.strip()
            ),
            llm_daily_budget=int(os.environ.get("AIRR_LLM_DAILY_BUDGET", "0")),
            llm_reservation=int(os.environ.get("AIRR_LLM_RESERVATION", "0")),
            llm_input_cost=int(os.environ.get("AIRR_LLM_INPUT_COST", "0")),
            llm_output_cost=int(os.environ.get("AIRR_LLM_OUTPUT_COST", "0")),
            llm_price_reference=os.environ.get("AIRR_LLM_PRICE_REFERENCE", ""),
        )

    @property
    def session_cookie(self):
        return "__Host-airr_session" if self.environment == "production" else "airr_dev_session"
