"""Compatibility exports for older tests and Alembic; all 15 canonical entities."""

from .core.identifiers import new_id, now_utc
from .core.ratelimit_models import RateLimitBucket
from .modules.audit.models import AuditEvent
from .modules.auth.models import BrowserSession, User
from .modules.automation.models import (
    AutomationConfig,
    AutomationDecision,
    PolicyRevision,
    ProviderProfile,
)
from .modules.classification.models import (
    AIBudgetReservation,
    AIProviderConfig,
    Classification,
    ProviderBudgetBucket,
    RoutingCategory,
)
from .modules.delivery.models import Delivery, DeliveryAttempt
from .modules.destinations.models import Destination
from .modules.health.models import WorkerHeartbeat
from .modules.jobs.models import Job
from .modules.requests.models import IdempotencyKey, Request
from .modules.sources.models import Source
from .modules.webhooks.models import WebhookNonce

__all__ = [
    "AutomationConfig",
    "AutomationDecision",
    "PolicyRevision",
    "ProviderProfile",
    "Request",
    "IdempotencyKey",
    "Job",
    "Delivery",
    "DeliveryAttempt",
    "AuditEvent",
    "Source",
    "WebhookNonce",
    "User",
    "BrowserSession",
    "Destination",
    "AIProviderConfig",
    "AIBudgetReservation",
    "Classification",
    "ProviderBudgetBucket",
    "RoutingCategory",
    "RateLimitBucket",
    "WorkerHeartbeat",
    "new_id",
    "now_utc",
]
