"""Dynamic routing categories, deterministic keyword rules, and prompt instructions."""

import json
import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...core.identifiers import now_utc
from ...core.problem import APIProblem
from ..audit.models import AuditEvent
from ..destinations.models import Destination
from .models import RoutingCategory
from .rules import DEFAULT_CATEGORY_SEEDS

CATEGORY_SLUG = re.compile(r"^[a-z][a-z0-9_-]{0,49}\Z")


def _normalize_keywords(raw: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw:
        word = str(item).strip()
        if not word or len(word) > 60:
            continue
        key = word.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(word)
        if len(cleaned) >= 50:
            break
    return cleaned


def _row_to_dict(row: RoutingCategory) -> dict:
    try:
        parsed = json.loads(row.keywords_json or "[]")
        keywords = [str(x) for x in parsed] if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        keywords = []
    return {
        "id": row.id,
        "name_en": row.name_en,
        "name_ar": row.name_ar,
        "keywords": keywords,
        "prompt_instruction": row.prompt_instruction,
        "default_priority": row.default_priority,
        "default_destination_id": row.default_destination_id,
        "enabled": row.enabled,
        "display_order": row.display_order,
        "version": row.version,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _seed_defaults_into_db(db) -> None:
    if db.scalar(select(RoutingCategory.id).limit(1)) is not None:
        return
    now = now_utc()
    for item in DEFAULT_CATEGORY_SEEDS:
        db.add(
            RoutingCategory(
                id=item["id"],
                name_en=item["name_en"],
                name_ar=item["name_ar"],
                keywords_json=json.dumps(list(item["keywords"]), ensure_ascii=False),
                prompt_instruction=item["prompt_instruction"],
                default_priority=item["default_priority"],
                default_destination_id=item["default_destination_id"],
                enabled=bool(item["enabled"]),
                display_order=int(item["display_order"]),
                version=1,
                updated_at=now,
            )
        )
    db.flush()


def load_categories(db, *, only_enabled: bool = False) -> list[dict]:
    rows = db.scalars(
        select(RoutingCategory).order_by(
            RoutingCategory.display_order.asc(), RoutingCategory.id.asc()
        )
    ).all()
    if not rows:
        items = [
            {
                "id": item["id"],
                "name_en": item["name_en"],
                "name_ar": item["name_ar"],
                "keywords": list(item["keywords"]),
                "prompt_instruction": item["prompt_instruction"],
                "default_priority": item["default_priority"],
                "default_destination_id": item["default_destination_id"],
                "enabled": bool(item["enabled"]),
                "display_order": int(item["display_order"]),
                "version": 1,
                "updated_at": None,
            }
            for item in DEFAULT_CATEGORY_SEEDS
        ]
    else:
        items = [_row_to_dict(r) for r in rows]
    if only_enabled:
        return [c for c in items if c["enabled"]]
    return items


def allowed_category_ids(db, *, only_enabled: bool = False) -> set[str]:
    return {c["id"] for c in load_categories(db, only_enabled=only_enabled)}


def list_categories_view(sf, trace_id: str | None = None) -> dict:
    with sf.begin() as db:
        _seed_defaults_into_db(db)
        items = load_categories(db, only_enabled=False)
        for item in items:
            item["trace_id"] = trace_id
        return {"items": items, "trace_id": trace_id}


def _validate_category_fields(
    db,
    *,
    name_en: str,
    name_ar: str,
    prompt_instruction: str,
    default_priority: str,
    default_destination_id: str | None,
) -> tuple[str, str, str, str | None]:
    clean_en = name_en.strip()
    clean_ar = name_ar.strip()
    clean_prompt = prompt_instruction.strip()
    if not clean_en or len(clean_en) > 80:
        raise APIProblem(422, "INVALID_INPUT", "Invalid English category name")
    if not clean_ar or len(clean_ar) > 80:
        raise APIProblem(422, "INVALID_INPUT", "Invalid Arabic category name")
    if len(clean_prompt) > 400:
        raise APIProblem(422, "INVALID_INPUT", "Prompt instruction is too long")
    if default_priority not in {"low", "normal", "high"}:
        raise APIProblem(422, "INVALID_INPUT", "Unsupported priority")
    dest_id = default_destination_id.strip() if default_destination_id else None
    if dest_id:
        if db.get(Destination, dest_id) is None:
            raise APIProblem(422, "INVALID_DESTINATION", "Default destination does not exist")
    else:
        dest_id = None
    return clean_en, clean_ar, clean_prompt, dest_id


def create_category(
    sf,
    *,
    category_id: str,
    name_en: str,
    name_ar: str,
    keywords: list[str],
    prompt_instruction: str,
    default_priority: str,
    default_destination_id: str | None,
    enabled: bool,
    display_order: int,
    actor_id: str | None,
    trace_id: str | None,
) -> dict:
    slug = category_id.strip().casefold()
    if not CATEGORY_SLUG.fullmatch(slug):
        raise APIProblem(422, "INVALID_INPUT", "Invalid category identifier")
    clean_keywords = _normalize_keywords(keywords)
    with sf.begin() as db:
        _seed_defaults_into_db(db)
        if db.get(RoutingCategory, slug) is not None:
            raise APIProblem(409, "ALREADY_EXISTS", "Category already exists")
        clean_en, clean_ar, clean_prompt, dest_id = _validate_category_fields(
            db,
            name_en=name_en,
            name_ar=name_ar,
            prompt_instruction=prompt_instruction,
            default_priority=default_priority,
            default_destination_id=default_destination_id,
        )
        row = RoutingCategory(
            id=slug,
            name_en=clean_en,
            name_ar=clean_ar,
            keywords_json=json.dumps(clean_keywords, ensure_ascii=False),
            prompt_instruction=clean_prompt,
            default_priority=default_priority,
            default_destination_id=dest_id,
            enabled=enabled,
            display_order=display_order,
            version=1,
            updated_at=now_utc(),
        )
        try:
            db.add(row)
            db.flush()
        except IntegrityError:
            raise APIProblem(409, "ALREADY_EXISTS", "Category already exists") from None
        db.add(
            AuditEvent(
                request_id=None,
                event_type="CATEGORY_CREATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status=slug,
            )
        )
        out = _row_to_dict(row)
        out["trace_id"] = trace_id
        return out


def update_category(
    sf,
    category_id: str,
    *,
    expected_version: int,
    name_en: str,
    name_ar: str,
    keywords: list[str],
    prompt_instruction: str,
    default_priority: str,
    default_destination_id: str | None,
    enabled: bool,
    display_order: int,
    actor_id: str | None,
    trace_id: str | None,
) -> dict:
    slug = category_id.strip().casefold()
    if slug == "other" and not enabled:
        raise APIProblem(422, "FALLBACK_REQUIRED", "Fallback category 'other' must remain enabled")
    clean_keywords = _normalize_keywords(keywords)
    with sf.begin() as db:
        _seed_defaults_into_db(db)
        row = db.scalar(select(RoutingCategory).where(RoutingCategory.id == slug).with_for_update())
        if row is None:
            raise APIProblem(404, "NOT_FOUND", "Category not found")
        if row.version != expected_version:
            raise APIProblem(
                409, "VERSION_CONFLICT", "Category changed. Refresh before trying again."
            )
        clean_en, clean_ar, clean_prompt, dest_id = _validate_category_fields(
            db,
            name_en=name_en,
            name_ar=name_ar,
            prompt_instruction=prompt_instruction,
            default_priority=default_priority,
            default_destination_id=default_destination_id,
        )
        row.name_en = clean_en
        row.name_ar = clean_ar
        row.keywords_json = json.dumps(clean_keywords, ensure_ascii=False)
        row.prompt_instruction = clean_prompt
        row.default_priority = default_priority
        row.default_destination_id = dest_id
        row.enabled = enabled
        row.display_order = display_order
        row.version += 1
        row.updated_at = now_utc()
        db.add(
            AuditEvent(
                request_id=None,
                event_type="CATEGORY_UPDATED",
                actor_type="admin",
                actor_id=actor_id,
                trace_id=trace_id,
                new_status=slug,
            )
        )
        out = _row_to_dict(row)
        out["trace_id"] = trace_id
        return out
