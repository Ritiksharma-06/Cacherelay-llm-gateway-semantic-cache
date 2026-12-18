"""JSON boundaries must agree on a single value for every field."""

import json
from typing import Never


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return fields


def _invalid_number(value: str) -> Never:
    raise ValueError("Non-finite JSON number")


def decode_json(data: bytes | bytearray) -> object:
    try:
        return json.loads(data, object_pairs_hook=_unique_fields, parse_constant=_invalid_number)
    except RecursionError:
        raise ValueError("JSON nesting limit exceeded") from None
