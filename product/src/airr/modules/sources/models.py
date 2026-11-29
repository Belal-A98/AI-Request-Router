"""Operator-provisioned sources; raw API keys are never persisted."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...core.identifiers import now_utc
from ...db import Base


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False, default="Default Source")
    key_digest: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    hmac_secret_ref: Mapped[str | None] = mapped_column(String(80))
    hmac_current_kid: Mapped[str | None] = mapped_column(String(80))
    webhook_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    connector_type: Mapped[str] = mapped_column(String(24), nullable=False, default="api_webhook")
    field_mapping: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    imap_config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    imap_credentials_encrypted: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False
    )
