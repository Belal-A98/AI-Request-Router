"""Administrator-approved outbound destinations, never arbitrary user URLs."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...core.identifiers import new_id, now_utc
from ...db import Base


class Destination(Base):
    __tablename__ = "destinations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    secret_ref: Mapped[str | None] = mapped_column(String(80))
    signing_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    host_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    connector_type: Mapped[str] = mapped_column(String(20), nullable=False, default="webhook")
    connector_config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    connector_credentials_encrypted: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="metadata_only")
    shared_fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    receiver_idempotency_capability: Mapped[str] = mapped_column(
        String(16), nullable=False, default="UNKNOWN"
    )
    dedupe_retention_seconds: Mapped[int | None] = mapped_column(Integer)
    proof_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proof_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proof_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc, onupdate=now_utc
    )
