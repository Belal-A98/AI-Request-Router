"""Durable one-time webhook nonces scoped by authenticated source."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from ...core.identifiers import now_utc
from ...db import Base


class WebhookNonce(Base):
    __tablename__ = "webhook_nonces"
    __table_args__ = (
        Index("ix_webhook_nonce_seen", "seen_at"),
        Index("ix_webhook_nonce_expires", "expires_at"),
    )

    source_id: Mapped[str] = mapped_column(String(50), ForeignKey("sources.id"), primary_key=True)
    nonce_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc
    )
