"""Public inbound configuration: authenticated JSON and mapped webhooks only."""

from ...core.problem import APIProblem
from .connectors import INBOUND_CONNECTOR_TYPES, validate_field_mapping


def prepare_source_connector(*, connector_type, field_mapping, **historical_fields):
    kind = (connector_type or "api_webhook").strip().lower()
    if kind not in INBOUND_CONNECTOR_TYPES:
        raise APIProblem(422, "INVALID_INPUT", "Unsupported inbound source connector type")
    mapping = validate_field_mapping(field_mapping) if kind == "mapped_webhook" else {}
    return kind, mapping, {}, None
