"""Public response DTOs are the source of truth for generated browser types."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Page[T](DTO):
    items: list[T]
    next_cursor: str | None = None
    as_of: datetime | None = None
    trace_id: str | None = None


class RequestSummary(DTO):
    id: str
    request_id: str
    source_id: str
    status: str
    category: str | None
    priority: str | None
    version: int
    created_at: datetime | None
    updated_at: datetime | None


class Proposal(DTO):
    model_version: str | None = None
    provider_profile_id: str | None = None
    provider_profile_version: int | None = None
    policy_revision_id: str | None = None
    route_rule_id: str | None = None
    status: str
    category: str | None
    priority: str | None
    reason: str | None
    mode: str
    confidence: float | None
    fallback_reason: str | None


class RequestTriageSummary(RequestSummary):
    subject: str


class DeliveryBrief(DTO):
    id: str
    destination_id: str | None = None
    destination: str = "internal"
    kind: str
    status: str
    version: int
    attempts_total: int = 0
    blocked_reason: str | None = None
    payload_policy: str | None = None
    shared_fields: dict[str, bool] = {}
    can_cancel: bool = False


class AutomationDecisionView(DTO):
    action: str
    reason: str
    rule_id: str | None = None
    profile_id: str | None = None
    policy_revision_id: str | None = None


class RequestDetail(RequestSummary):
    approval_mode: str = "human"
    approval_policy_revision: str | None = None
    automation_decisions: list[AutomationDecisionView] = []
    external_id: str
    subject: str
    message: str
    reason: str | None
    rejection_reason: str | None
    classifier_mode: str | None
    failure_stage: str | None
    approved_by: str | None
    approved_at: datetime | None
    classifications: list[Proposal]
    active_delivery: DeliveryBrief | None = None


class DailyMetricPoint(DTO):
    day: str
    total: int
    completed: int = 0
    rejected: int = 0


class Overview(DTO):
    counts_by_status: dict[str, int]
    total: int
    as_of: datetime
    counts_by_category: dict[str, int] = {}
    counts_by_priority: dict[str, int] = {}
    daily_volume: list[DailyMetricPoint] = []
    ai_agreement_rate: float | None = None
    ai_agreement_sample_count: int = 0
    avg_review_seconds: float | None = None
    utc_scope: str = "UTC"
    trace_id: str | None = None


class UserView(DTO):
    id: str
    email: str
    role: Literal["admin", "reviewer"]
    enabled: bool
    version: int
    trace_id: str | None = None


class SourceView(DTO):
    id: str
    name: str
    enabled: bool
    version: int
    created_at: datetime | None = None
    webhook_secret_configured: bool = False
    webhook_key_id: str | None = None
    connector_type: Literal["api_webhook", "mapped_webhook"] = "api_webhook"
    field_mapping: dict[str, str] = {}
    trace_id: str | None = None


class SourceCredential(SourceView):
    api_key: str


class SourceWebhookSecret(SourceView):
    webhook_secret: str


class DestinationView(DTO):
    id: str
    name: str
    url: str
    https_url: str
    enabled: bool
    revision: int
    version: int
    signing_key_id: str | None = None
    signing_configured: bool = False
    host_approved: bool = False
    connector_type: Literal["webhook"] = "webhook"
    connector_config: dict[str, str | int | bool] = {}
    payload_policy: Literal["metadata_only", "approved_details"]
    shared_fields: dict[str, bool]
    receiver_idempotency_capability: str
    dedupe_retention_seconds: int | None
    proof_expires_at: datetime | None
    ready: bool = False
    blocking_reasons: list[str] = []
    trace_id: str | None = None


class DestinationPingResult(DTO):
    ok: bool
    error_code: str | None = None
    status_code: int | None = None
    latency_ms: int
    resolved_host: str | None = None
    resolved_ip: str | None = None
    signed_probe: bool = False
    trace_id: str | None = None


class DestinationOption(DTO):
    id: str
    name: str
    revision: int
    connector_type: str = "webhook"
    payload_policy: str
    shared_fields: dict[str, bool]
    ready: bool = False
    blocking_reasons: list[str] = []


class SourceOption(DTO):
    id: str
    name: str


class CategoryOption(DTO):
    id: str
    name_en: str
    name_ar: str
    default_priority: str
    default_destination_id: str | None = None


class CategoryView(DTO):
    id: str
    name_en: str
    name_ar: str
    keywords: list[str]
    prompt_instruction: str
    default_priority: Literal["low", "normal", "high"]
    default_destination_id: str | None = None
    enabled: bool
    display_order: int
    version: int
    updated_at: datetime | None = None
    trace_id: str | None = None


class ReviewOptions(DTO):
    sources: list[SourceOption]
    destinations: list[DestinationOption]
    categories: list[CategoryOption] = []
    internal_delivery_available: bool
    trace_id: str | None = None


class SessionContext(DTO):
    role: Literal["admin", "reviewer"]
    csrf_token: str
    user_id: str | None = None
    trace_id: str | None = None


class BudgetUsageView(DTO):
    day_utc: str
    used_microunits: int
    reserved_microunits: int
    overrun_microunits: int = 0
    limit_microunits: int
    overrun_alert: bool = False


class AIConfigView(DTO):
    source: Literal["database", "environment"]
    classifier_mode: Literal["rules", "llm", "hybrid"]
    base_url: str
    model: str
    allow_private_endpoint: bool
    api_key_configured: bool
    daily_budget_microunits: int
    reservation_microunits: int
    input_cost_microunits: int
    output_cost_microunits: int
    price_reference: str
    operator_consent: bool
    version: int
    updated_at: datetime | None = None
    budget_today: BudgetUsageView
    trace_id: str | None = None


class AIConnectionTestResult(DTO):
    ok: bool
    error_code: str | None = None
    latency_ms: int
    category: str | None = None
    priority: str | None = None
    confidence: float | None = None
    reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    trace_id: str | None = None
