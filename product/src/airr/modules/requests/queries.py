"""Bounded request views and signed, principal-bound cursor pagination."""

import base64
import csv
import hashlib
import hmac
import io
import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select, tuple_

from ...core.problem import APIProblem
from ...core.transactions import aware, database_now
from ..audit.models import AuditEvent
from ..automation.models import AutomationDecision
from ..classification.category_service import allowed_category_ids
from ..classification.models import Classification
from ..delivery.models import Delivery, DeliveryAttempt
from .models import Request
from .serialization import request_to_dict

STATUSES = {
    "RECEIVED",
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "COMPLETED",
    "FAILED",
    "NEEDS_ATTENTION",
    "DELIVERY_UNKNOWN",
    "CLOSED_UNRESOLVED",
}

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_utc_query_bound(raw: str | datetime | date, *, is_end: bool) -> tuple[datetime, bool]:
    if isinstance(raw, datetime):
        return aware(raw).astimezone(UTC), False
    if isinstance(raw, date):
        dt = datetime(raw.year, raw.month, raw.day, tzinfo=UTC)
        return (dt + timedelta(days=1), True) if is_end else (dt, True)
    if not isinstance(raw, str):
        raise APIProblem(422, "INVALID_INPUT", "Invalid date filter")
    cleaned = raw.strip()
    if _DATE_ONLY_RE.fullmatch(cleaned):
        try:
            d = date.fromisoformat(cleaned)
        except ValueError:
            raise APIProblem(422, "INVALID_INPUT", "Invalid date filter") from None
        dt = datetime(d.year, d.month, d.day, tzinfo=UTC)
        return (dt + timedelta(days=1), True) if is_end else (dt, True)
    try:
        parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError:
        raise APIProblem(422, "INVALID_INPUT", "Invalid date filter") from None
    return aware(parsed).astimezone(UTC), False


def filters(
    status=None,
    category=None,
    priority=None,
    source_id=None,
    created_from=None,
    created_to=None,
    q=None,
    allowed_categories=None,
):
    valid_categories = (
        allowed_categories
        if allowed_categories is not None
        else {"billing", "sales", "support", "other"}
    )
    if (
        status
        and status not in STATUSES
        or category
        and category not in valid_categories
        or priority
        and priority not in {"low", "normal", "high"}
    ):
        raise APIProblem(422, "INVALID_INPUT", "Unsupported request filter")
    if q and len(q) > 100:
        raise APIProblem(422, "INVALID_INPUT", "Search is limited to 100 characters")
    values = []
    for column, value in (
        (Request.status, status),
        (Request.category, category),
        (Request.priority, priority),
        (Request.source_id, source_id),
    ):
        if value:
            values.append(column == value)
    if created_from:
        start_dt, _ = _parse_utc_query_bound(created_from, is_end=False)
        values.append(Request.created_at >= start_dt)
    if created_to:
        end_dt, _ = _parse_utc_query_bound(created_to, is_end=True)
        values.append(Request.created_at < end_dt)
    if created_from and created_to:
        start_dt, _ = _parse_utc_query_bound(created_from, is_end=False)
        end_dt, _ = _parse_utc_query_bound(created_to, is_end=True)
        if start_dt >= end_dt:
            raise APIProblem(422, "INVALID_INPUT", "Invalid date range")
    if q:
        cleaned_q = q.strip()
        if cleaned_q:
            escaped = _escape_like(cleaned_q)
            pattern = f"%{escaped}%"
            values.append(
                (Request.id.ilike(pattern, escape="\\"))
                | (Request.external_id.ilike(pattern, escape="\\"))
                | (Request.subject.ilike(pattern, escape="\\"))
                | (Request.message.ilike(pattern, escape="\\"))
            )
    return values


def _encode(body, key):
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    mac = hmac.new(key.encode(), raw, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(raw + mac).decode().rstrip("=")


def _decode(token, key, scope, principal, now):
    try:
        if len(token) > 4096:
            raise ValueError()
        decoded = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        raw, mac = decoded[:-32], decoded[-32:]
        if not hmac.compare_digest(mac, hmac.new(key.encode(), raw, hashlib.sha256).digest()):
            raise ValueError()
        body = json.loads(raw)
        if (
            body["scope"] != scope
            or body["principal"] != principal
            or body["expires"] <= now.timestamp()
        ):
            raise ValueError()
        return body
    except (ValueError, KeyError, TypeError):
        raise APIProblem(
            422, "INVALID_CURSOR", "Refresh the list after changing filters or session"
        ) from None


def list_requests(
    sf,
    limit=25,
    offset=0,
    status=None,
    category=None,
    *,
    priority=None,
    source_id=None,
    created_from=None,
    created_to=None,
    q=None,
    cursor=None,
    principal_id="",
    cursor_key="",
    include_subject: bool = False,
):
    if not 1 <= limit <= 100 or offset < 0 or (cursor and offset):
        raise APIProblem(422, "INVALID_INPUT", "Invalid pagination")
    scope = hashlib.sha256(
        json.dumps(
            [
                status,
                category,
                priority,
                source_id,
                str(created_from),
                str(created_to),
                q,
                bool(include_subject),
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    with sf() as db:
        predicates = filters(
            status,
            category,
            priority,
            source_id,
            created_from,
            created_to,
            q,
            allowed_categories=allowed_category_ids(db),
        )
        now = database_now(db)
        query = select(Request).where(*predicates)
        upper = None
        if cursor:
            if not cursor_key:
                raise APIProblem(503, "CURSOR_NOT_CONFIGURED", "Cursor signing is not configured")
            body = _decode(cursor, cursor_key, scope, principal_id, now)
            upper = body["upper"]
            last = body["last"]
            query = query.where(
                tuple_(Request.created_at, Request.id) < (datetime.fromisoformat(last[0]), last[1]),
                tuple_(Request.created_at, Request.id)
                <= (datetime.fromisoformat(upper[0]), upper[1]),
            )
        rows = db.scalars(
            query.order_by(Request.created_at.desc(), Request.id.desc())
            .offset(offset)
            .limit(limit + 1)
        ).all()
        more = len(rows) > limit
        rows = rows[:limit]
        next_cursor = None
        if rows and more and cursor_key:
            upper = upper or [aware(rows[0].created_at).isoformat(), rows[0].id]
            next_cursor = _encode(
                {
                    "scope": scope,
                    "principal": principal_id,
                    "expires": (now + timedelta(minutes=15)).timestamp(),
                    "upper": upper,
                    "last": [aware(rows[-1].created_at).isoformat(), rows[-1].id],
                },
                cursor_key,
            )
        return {
            "items": [
                request_to_dict(row, detail=False, include_subject=include_subject) for row in rows
            ],
            "next_cursor": next_cursor,
            "as_of": now.isoformat(),
        }


def get_request(sf, request_id):
    with sf() as db:
        req = db.get(Request, request_id)
        if req is None:
            raise APIProblem(404, "NOT_FOUND", "Request not found")
        result = request_to_dict(req)
        rows = db.scalars(
            select(Classification)
            .where(Classification.request_id == req.id)
            .order_by(Classification.created_at, Classification.id)
        ).all()
        result["automation_decisions"] = [
            {
                key: getattr(decision, key)
                for key in ("action", "reason", "rule_id", "profile_id", "policy_revision_id")
            }
            for decision in db.scalars(
                select(AutomationDecision)
                .where(AutomationDecision.request_id == req.id)
                .order_by(AutomationDecision.created_at.desc())
                .limit(20)
            )
        ]
        result["classifications"] = [
            {
                "model_version": c.model_version,
                "provider_profile_id": c.provider_profile_id,
                "provider_profile_version": c.provider_profile_version,
                "policy_revision_id": c.policy_revision_id,
                "route_rule_id": c.route_rule_id,
                "status": c.status,
                "category": c.proposed_category,
                "priority": c.proposed_priority,
                "reason": c.reason,
                "mode": c.provider_mode,
                "confidence": float(c.confidence) if c.confidence is not None else None,
                "fallback_reason": c.fallback_reason,
            }
            for c in rows
        ]
        active_delivery = db.scalar(
            select(Delivery)
            .where(Delivery.request_id == req.id, Delivery.status != "CANCELLED")
            .order_by(Delivery.created_at.desc(), Delivery.id.desc())
            .limit(1)
        )
        if active_delivery is None:
            result["active_delivery"] = None
        else:
            has_attempt = (
                db.scalar(
                    select(DeliveryAttempt.id)
                    .where(DeliveryAttempt.delivery_id == active_delivery.id)
                    .limit(1)
                )
                is not None
            )
            result["active_delivery"] = {
                "id": active_delivery.id,
                "destination_id": active_delivery.destination_id,
                "destination": active_delivery.destination,
                "kind": active_delivery.kind,
                "status": active_delivery.status,
                "version": active_delivery.version,
                "attempts_total": active_delivery.attempts_total,
                "blocked_reason": active_delivery.blocked_reason,
                "payload_policy": active_delivery.payload_policy,
                "shared_fields": dict(active_delivery.shared_fields or {}),
                "can_cancel": (
                    active_delivery.status == "PENDING"
                    and active_delivery.attempts_total == 0
                    and (active_delivery.attempts or 0) == 0
                    and active_delivery.lease_token is None
                    and active_delivery.lease_expires_at is None
                    and not has_attempt
                    and req.status == "APPROVED"
                    and req.redacted_at is None
                ),
            }
        return result


def get_request_events(sf, request_id, limit=50, offset=0):
    if not 1 <= limit <= 100 or offset < 0:
        raise APIProblem(422, "INVALID_INPUT", "Invalid pagination")
    with sf() as db:
        if db.get(Request, request_id) is None:
            raise APIProblem(404, "NOT_FOUND", "Request not found")
        rows = db.scalars(
            select(AuditEvent)
            .where(AuditEvent.request_id == request_id)
            .order_by(AuditEvent.created_at, AuditEvent.id)
            .limit(limit)
            .offset(offset)
        ).all()
        return {
            "items": [
                {
                    "event_type": e.event_type,
                    "actor_type": e.actor_type,
                    "created_at": aware(e.created_at).isoformat(),
                    "actor_id": e.actor_id,
                    "previous_status": e.previous_status,
                    "new_status": e.new_status,
                }
                for e in rows
            ]
        }


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_APPROVED_DECIDED_STATUSES = {
    "APPROVED",
    "COMPLETED",
    "FAILED",
    "NEEDS_ATTENTION",
    "DELIVERY_UNKNOWN",
    "CLOSED_UNRESOLVED",
}


def csv_safe_cell(value: object) -> str:
    """Neutralize spreadsheet formula triggers while normalizing line breaks."""
    if value is None:
        return ""
    text = str(value).replace("\r", " ").replace("\n", " ")
    stripped = text.lstrip(" ")
    if text and (text[0] in _FORMULA_PREFIXES or (stripped and stripped[0] in _FORMULA_PREFIXES)):
        return "'" + text
    return text


def export_requests_csv(
    sf,
    *,
    limit: int = 500,
    status=None,
    category=None,
    priority=None,
    source_id=None,
    created_from=None,
    created_to=None,
    q=None,
) -> str:
    if not 1 <= limit <= 1000:
        raise APIProblem(422, "INVALID_INPUT", "Export limit must be between 1 and 1000")
    with sf() as db:
        predicates = filters(
            status,
            category,
            priority,
            source_id,
            created_from,
            created_to,
            q,
            allowed_categories=allowed_category_ids(db),
        )
        rows = db.scalars(
            select(Request)
            .where(*predicates)
            .order_by(Request.created_at.desc(), Request.id.desc())
            .limit(limit)
        ).all()
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "request_id",
                "external_id",
                "source_id",
                "status",
                "category",
                "priority",
                "classifier_mode",
                "created_at",
                "approved_at",
            ]
        )
        for row in rows:
            writer.writerow(
                [
                    csv_safe_cell(row.id),
                    csv_safe_cell(row.external_id),
                    csv_safe_cell(getattr(row, "source_id", "default")),
                    csv_safe_cell(row.status),
                    csv_safe_cell(row.category),
                    csv_safe_cell(row.priority),
                    csv_safe_cell(row.classifier_mode),
                    csv_safe_cell(aware(row.created_at).isoformat() if row.created_at else ""),
                    csv_safe_cell(aware(row.approved_at).isoformat() if row.approved_at else ""),
                ]
            )
        return buf.getvalue()


def get_overview(sf, trace_id=None, **kwargs):
    with sf() as db:
        allowed = allowed_category_ids(db)
        predicates = filters(allowed_categories=allowed, **kwargs)
        counts = dict(
            db.execute(
                select(Request.status, func.count()).where(*predicates).group_by(Request.status)
            ).all()
        )
        category_rows = db.execute(
            select(Request.category, func.count()).where(*predicates).group_by(Request.category)
        ).all()
        priority_rows = db.execute(
            select(Request.priority, func.count()).where(*predicates).group_by(Request.priority)
        ).all()

        day_buckets: dict[str, dict[str, int]] = defaultdict(
            lambda: {"total": 0, "completed": 0, "rejected": 0}
        )
        duration_sum = 0.0
        duration_count = 0

        stream = db.execute(
            select(Request.status, Request.created_at, Request.approved_at)
            .where(*predicates)
            .execution_options(yield_per=1000)
        )
        for status_val, created_at, approved_at in stream:
            if created_at is not None:
                day_key = aware(created_at).astimezone(UTC).date().isoformat()
                bucket = day_buckets[day_key]
                bucket["total"] += 1
                if status_val == "COMPLETED":
                    bucket["completed"] += 1
                elif status_val == "REJECTED":
                    bucket["rejected"] += 1
                if approved_at is not None:
                    seconds = (aware(approved_at) - aware(created_at)).total_seconds()
                    duration_sum += max(0.0, seconds)
                    duration_count += 1

        # Agreement strictly compares latest VALID LLM proposal against human-approved requests.
        latest_pairs: dict[str, tuple[str, str]] = {}
        cls_stream = db.execute(
            select(Request.id, Request.category, Classification.proposed_category)
            .join(Classification, Classification.request_id == Request.id)
            .where(
                *predicates,
                Request.status.in_(_APPROVED_DECIDED_STATUSES),
                Request.approved_at.is_not(None),
                Request.approval_mode == "human",
                Request.category.is_not(None),
                Classification.status == "VALID",
                Classification.provider_mode == "llm",
                Classification.proposed_category.is_not(None),
            )
            .order_by(
                Classification.created_at.asc(),
                Classification.attempt_no.asc(),
                Classification.id.asc(),
            )
            .execution_options(yield_per=1000)
        )
        for req_id, final_cat, proposed_cat in cls_stream:
            latest_pairs[req_id] = (final_cat, proposed_cat)

        sample_count = len(latest_pairs)
        agreement_rate = (
            round(sum(final == prop for final, prop in latest_pairs.values()) / sample_count, 4)
            if sample_count > 0
            else None
        )

        today = database_now(db).astimezone(UTC).date()
        recent_days = [(today - timedelta(days=offset)).isoformat() for offset in range(13, -1, -1)]
        daily_volume = [{"day": day, **day_buckets[day]} for day in recent_days]
        avg_review_seconds = round(duration_sum / duration_count, 1) if duration_count > 0 else None

        return {
            "counts_by_status": {s.lower(): counts.get(s, 0) for s in sorted(STATUSES)},
            "total": sum(counts.values()),
            "as_of": database_now(db).isoformat(),
            "counts_by_category": {
                (cat or "unclassified"): cnt for cat, cnt in category_rows if cnt > 0
            },
            "counts_by_priority": {
                (prio or "unknown"): cnt for prio, cnt in priority_rows if cnt > 0
            },
            "daily_volume": daily_volume,
            "ai_agreement_rate": agreement_rate,
            "ai_agreement_sample_count": sample_count,
            "avg_review_seconds": avg_review_seconds,
            "utc_scope": "UTC",
            "trace_id": trace_id,
        }
