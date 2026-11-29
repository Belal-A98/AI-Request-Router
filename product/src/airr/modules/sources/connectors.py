"""Safe inbound field mapping extraction for n8n/Make/webform JSON payloads."""

import re

from ...core.problem import APIProblem
from ..requests.schemas import Intake

INBOUND_CONNECTOR_TYPES = {"api_webhook", "mapped_webhook"}
ALLOWED_MAPPED_FIELDS = ("external_id", "subject", "message")
_DOT_PATH = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,49}(?:\.[A-Za-z0-9_][A-Za-z0-9_-]{0,49}){0,2}\Z"
)


def validate_field_mapping(raw_mapping: dict | None) -> dict[str, str]:
    """Validate and normalize operator dot-path mapping (max depth 3, safe identifiers only)."""
    if not raw_mapping:
        return {}
    if not isinstance(raw_mapping, dict):
        raise APIProblem(422, "INVALID_INPUT", "Field mapping must be an object")
    cleaned: dict[str, str] = {}
    for target_field, source_path in raw_mapping.items():
        if target_field not in ALLOWED_MAPPED_FIELDS:
            raise APIProblem(422, "INVALID_INPUT", "Unsupported mapped target field")
        if source_path is None:
            continue
        path = str(source_path).strip()
        if not path:
            continue
        if not _DOT_PATH.fullmatch(path) or any(seg.startswith("__") for seg in path.split(".")):
            raise APIProblem(422, "INVALID_INPUT", "Invalid dot-path in field mapping")
        cleaned[target_field] = path
    return cleaned


def _resolve_dot_path(payload: dict, path: str):
    current: object = payload
    for segment in path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return None
        current = current[segment]
    return current


def extract_mapped_intake(raw_obj: dict, mapping: dict | None) -> Intake:
    """Map one arbitrary webhook JSON object into canonical Intake schema."""
    if not isinstance(raw_obj, dict):
        raise ValueError("JSON object required")
    active = validate_field_mapping(mapping)
    extracted: dict[str, str] = {}
    for field in ALLOWED_MAPPED_FIELDS:
        path = active.get(field, field)
        val = _resolve_dot_path(raw_obj, path)
        if val is None or isinstance(val, (dict, list)):
            raise ValueError(f"Missing scalar mapped field: {field}")
        extracted[field] = val if isinstance(val, str) else str(val)
    return Intake.model_validate(extracted)
