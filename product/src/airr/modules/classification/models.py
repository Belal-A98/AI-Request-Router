"""Classification result entity, provider budget buckets, and BYOK runtime config."""

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...core.identifiers import new_id, now_utc
from ...db import Base


class Classification(Base):
    __tablename__ = "classifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("requests.id"), nullable=False, index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    provider_mode: Mapped[str] = mapped_column(String(16), nullable=False)  # rules/llm/hybrid
    model_version: Mapped[str | None] = mapped_column(String(120))
    provider_profile_id: Mapped[str | None] = mapped_column(String(36))
    provider_profile_version: Mapped[int | None] = mapped_column(Integer)
    policy_revision_id: Mapped[str | None] = mapped_column(String(36))
    route_rule_id: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(80))
    proposed_category: Mapped[str | None] = mapped_column(String(50))
    proposed_priority: Mapped[str | None] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(255))
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 4))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="VALID"
    )  # VALID/INVALID/FAILED
    fallback_reason: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )


class ProviderBudgetBucket(Base):
    __tablename__ = "provider_budget_buckets"

    provider_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    day_utc: Mapped[date] = mapped_column(Date, primary_key=True)
    reserved_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overrun_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    limit_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=10000000)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AIBudgetReservation(Base):
    __tablename__ = "ai_budget_reservations"
    __table_args__ = (
        UniqueConstraint("job_id", "attempt_no", name="uq_ai_budget_res_job_attempt"),
        Index("ix_ai_budget_res_status_expires", "status", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="classification")
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("jobs.id"), index=True, nullable=True
    )
    request_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("requests.id"), index=True, nullable=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    provider_id: Mapped[str] = mapped_column(String(120), nullable=False, default="instance")
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    day_utc: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RESERVED", index=True)
    reserved_microunits: Mapped[int] = mapped_column(Integer, nullable=False)
    settled_microunits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overrun_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    call_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc, onupdate=now_utc
    )


class AIProviderConfig(Base):
    __tablename__ = "ai_provider_configs"
    __table_args__ = (
        CheckConstraint("classifier_mode IN ('rules', 'llm', 'hybrid')", name="ck_ai_config_mode"),
        CheckConstraint(
            "daily_budget_microunits >= 0 AND reservation_microunits >= 0 "
            "AND input_cost_microunits >= 0 AND output_cost_microunits >= 0",
            name="ck_ai_config_budget_nonnegative",
        ),
        CheckConstraint("version >= 1", name="ck_ai_config_version_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="default")
    classifier_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="rules")
    base_url: Mapped[str] = mapped_column(
        String(500), nullable=False, default="https://api.openai.com/v1"
    )
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    allow_private_endpoint: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    api_key_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    daily_budget_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reservation_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_cost_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_cost_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    price_reference: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    operator_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )


class RoutingCategory(Base):
    __tablename__ = "routing_categories"
    __table_args__ = (
        CheckConstraint(
            "default_priority IN ('low', 'normal', 'high')",
            name="ck_routing_category_priority",
        ),
        CheckConstraint("version >= 1", name="ck_routing_category_version_positive"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    name_en: Mapped[str] = mapped_column(String(80), nullable=False)
    name_ar: Mapped[str] = mapped_column(String(80), nullable=False)
    keywords_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    prompt_instruction: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    default_priority: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    default_destination_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("destinations.id", ondelete="SET NULL"), nullable=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, nullable=False
    )
