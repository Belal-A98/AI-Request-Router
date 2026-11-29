"""Stored intake request and its state/version, plus source-bound idempotency keys."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...core.identifiers import new_id, now_utc
from ...db import Base


class Request(Base):
    __tablename__ = "requests"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_request_source_external"),
        CheckConstraint(
            "length(trim(external_id)) BETWEEN 1 AND 120", name="ck_request_external_id"
        ),
        CheckConstraint("length(trim(subject)) BETWEEN 1 AND 200", name="ck_request_subject"),
        CheckConstraint("length(trim(message)) BETWEEN 1 AND 10000", name="ck_request_message"),
        Index("ix_req_status_created", "status", "created_at"),
        Index("uq_request_source_external_digest", "source_id", "external_id_digest", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("sources.id"), nullable=False, default="default"
    )
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    external_id_digest: Mapped[str | None] = mapped_column(String(64))
    hash_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="RECEIVED")
    category: Mapped[str | None] = mapped_column(String(50))
    priority: Mapped[str | None] = mapped_column(String(20))
    classifier_mode: Mapped[str | None] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(255))
    rejection_reason: Mapped[str | None] = mapped_column(String(255))
    failure_stage: Mapped[str | None] = mapped_column(String(32))
    redacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    legal_hold: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="human")
    approval_policy_revision: Mapped[str | None] = mapped_column(String(36))
    approved_by: Mapped[str | None] = mapped_column(String(36))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False
    )


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (Index("ix_idempotency_keys_expires", "expires_at"),)

    source_id: Mapped[str] = mapped_column(String(50), ForeignKey("sources.id"), primary_key=True)
    key_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("requests.id"), nullable=False, index=True
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
