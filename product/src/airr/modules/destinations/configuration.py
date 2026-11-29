"""Validate the sole public outbound connector without changing URL safety."""

from ...core.problem import APIProblem
from .validation import validate_destination_url


def prepare_connector(*, connector_type, url, connector_config, **historical_fields):
    kind = (connector_type or "webhook").strip().lower()
    if kind != "webhook" or connector_config:
        raise APIProblem(422, "INVALID_INPUT", "Only the generic webhook connector is supported")
    try:
        normalized = validate_destination_url(url or "")
    except ValueError:
        raise APIProblem(422, "INVALID_DESTINATION", "Destination URL is not allowed") from None
    return kind, normalized, {}, None
