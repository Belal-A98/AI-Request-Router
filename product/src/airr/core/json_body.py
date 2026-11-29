"""Strict JSON decoding shared by ordinary and authenticated webhook intake."""

import json


def decode_object(raw: bytes) -> dict:
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("non-finite number")

    value = json.loads(
        raw.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_constant
    )
    if not isinstance(value, dict):
        raise ValueError("JSON object required")
    return value
