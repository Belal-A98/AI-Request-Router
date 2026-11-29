"""Versioned policy snapshots and encrypted provider profiles."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ...core.identifiers import new_id, now_utc
from ...db import Base


class ProviderProfile(Base):
    __tablename__ = "provider_profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    capabilities: Mapped[str] = mapped_column(Text, nullable=False, default="")
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    api_key_ciphertext: Mapped[str | None] = mapped_column(Text)
    allow_private_endpoint: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    operator_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    input_cost_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    output_cost_microunits: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    price_reference: Mapped[str] = mapped_column(String(500), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc
    )


class AutomationConfig(Base):
    __tablename__ = "automation_config"
    id: Mapped[str] = mapped_column(String(16), primary_key=True, default="default")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    draft: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    active_revision_id: Mapped[str | None] = mapped_column(String(36))
    preview_hash: Mapped[str | None] = mapped_column(String(64))
    preview_actor: Mapped[str | None] = mapped_column(String(36))
    preview_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicyRevision(Base):
    __tablename__ = "policy_revisions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document: Mapped[dict] = mapped_column(JSON, nullable=False)
    profile_versions: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    actor_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc
    )


class AutomationDecision(Base):
    __tablename__ = "automation_decisions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("requests.id"), nullable=False, index=True
    )
    policy_revision_id: Mapped[str | None] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str] = mapped_column(String(80), nullable=False)
    rule_id: Mapped[str | None] = mapped_column(String(80))
    profile_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_utc
    )
