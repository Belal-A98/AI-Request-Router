"""Durable outbound delivery state and attempt ledger."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...core.identifiers import new_id, now_utc
from ...db import Base


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        Index(
            "ux_delivery_active_request",
            "request_id",
            unique=True,
            sqlite_where=text("status != 'CANCELLED'"),
            postgresql_where=text("status != 'CANCELLED'"),
        ),
        Index("ix_delivery_retry_due", "status", "next_attempt_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("requests.id"), nullable=False, index=True
    )
    destination: Mapped[str] = mapped_column(String(60), nullable=False, default="internal")
    destination_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("destinations.id"))
    destination_revision: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="internal"
    )  # internal/webhook
    status: Mapped[str] = mapped_column(String(25), nullable=False, default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempts_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cycle_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_send_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dedupe_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_reason: Mapped[str | None] = mapped_column(String(80))
    redacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status_code: Mapped[int | None] = mapped_column(Integer)
    last_error_code: Mapped[str | None] = mapped_column(String(40))
    delivery_key: Mapped[str | None] = mapped_column(String(64))
    payload_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="metadata_only")
    shared_fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    payload_snapshot: Mapped[dict | None] = mapped_column(JSON)
    payload_canonical_bytes: Mapped[bytes | None] = mapped_column(LargeBinary)
    payload_sha256: Mapped[str | None] = mapped_column(String(64))
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False
    )


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (UniqueConstraint("delivery_id", "attempt_no", name="uq_delivery_attempt_no"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    delivery_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("deliveries.id"), nullable=False, index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_token_digest: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(
        String(32)
    )  # SUCCESS, UNKNOWN, FAILED, SEND_UNKNOWN
    status_code: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(80))
    evidence_ref: Mapped[str | None] = mapped_column(String(200))
    quiescence_receipt: Mapped[str | None] = mapped_column(String(200))
    actor_id: Mapped[str | None] = mapped_column(String(36))
