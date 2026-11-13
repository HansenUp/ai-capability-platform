"""Bounded, fail-closed JSON output contracts shared by Console and Runtime.

Finite nonrecursive Draft 2020-12 subset. Unsupported keywords fail at configuration
time rather than being silently ignored. Rejection never exposes the rejected value.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

DIALECT = "https://json-schema.org/draft/2020-12/schema"
MAX_SCHEMA_BYTES = 32768
MAX_OUTPUT_BYTES = 262144
MAX_OUTPUT_EVENTS = 1024
KEYWORDS = {
    "$schema", "title", "description", "type", "properties", "required",
    "additionalProperties", "items", "enum", "const", "minLength", "maxLength",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minItems", "maxItems", "minProperties", "maxProperties",
}
TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}


class OutputSchemaError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _invalid(message: str) -> OutputSchemaError:
    return OutputSchemaError("OUTPUT_SCHEMA_CONFIG_INVALID", message)


def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        raise _invalid("output_schema must contain finite canonical JSON") from None


@dataclass(frozen=True)
class OutputContract:
    schema: dict[str, Any]
    sha256: str

    def evidence(self) -> dict[str, Any]:
        return {"mode": "strict-json-schema", "dialect": "2020-12-bounded-v1", "schema_sha256": self.sha256,
                "max_output_bytes": MAX_OUTPUT_BYTES, "delivery": "validated-final-only"}


def config_of(config: dict[str, Any] | None) -> OutputContract | None:
    if not config or "output_schema" not in config:
        return None
    schema = config["output_schema"]
    if not isinstance(schema, dict) or not schema:
        raise _invalid("output_schema must be a nonempty JSON Schema object; remove the key to disable")
    serialized = _canonical(schema)
    try:
        size = len(serialized.encode("utf-8"))
    except UnicodeError:
        raise _invalid("output_schema contains invalid Unicode") from None
    if size > MAX_SCHEMA_BYTES:
        raise _invalid("output_schema exceeds 32 KiB")
    schema = json.loads(serialized)
    nodes = 0

    def walk(node: Any, depth: int) -> None:
        nonlocal nodes
        nodes += 1
        if depth > 12 or nodes > 256:
            raise _invalid("output_schema exceeds depth 12 or 256 schema nodes")
        if not isinstance(node, dict) or not node:
            raise _invalid("every schema node must be an object with an explicit type")
        if set(node) - KEYWORDS:
            raise _invalid("output_schema contains unsupported keywords (references, regex, format and combinators are unsupported)")
        if "$schema" in node and node["$schema"] != DIALECT:
            raise _invalid("output_schema dialect must be Draft 2020-12")
        kind = node.get("type")
        kinds = kind if isinstance(kind, list) else [kind]
        if not kinds or any(not isinstance(t, str) or t not in TYPES for t in kinds) or len(set(kinds)) != len(kinds):
            raise _invalid("every schema node needs an explicit valid type or unique type union")
        if "object" in kinds:
            if node.get("additionalProperties") is not False:
                raise _invalid("object schemas must explicitly set additionalProperties:false")
            props = node.get("properties", {})
            if not isinstance(props, dict) or len(props) > 128:
                raise _invalid("object properties must be a map with at most 128 fields")
            for child in props.values():
                walk(child, depth + 1)
            required = node.get("required", [])
            if not isinstance(required, list) or any(not isinstance(k, str) or k not in props for k in required):
                raise _invalid("required must reference declared properties")
        elif {"properties", "required", "additionalProperties", "minProperties", "maxProperties"} & node.keys():
            raise _invalid("object keywords require object type")
        if "array" in kinds:
            if "items" not in node:
                raise _invalid("array schemas require an items schema")
            walk(node["items"], depth + 1)
        elif {"items", "minItems", "maxItems"} & node.keys():
            raise _invalid("array keywords require array type")
        if {"minLength", "maxLength"} & node.keys() and "string" not in kinds:
            raise _invalid("string keywords require string type")
        numeric_keys = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"}
        if numeric_keys & node.keys() and not {"number", "integer"} & set(kinds):
            raise _invalid("numeric keywords require numeric type")
        if "enum" in node and (not isinstance(node["enum"], list) or not 1 <= len(node["enum"]) <= 64):
            raise _invalid("enum must contain 1 to 64 values")

    walk(schema, 0)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        raise _invalid("output_schema does not satisfy the supported Draft 2020-12 schema grammar") from None
    return OutputContract(schema, hashlib.sha256(serialized.encode("utf-8")).hexdigest())


def validate_output(contract: OutputContract, text: str, stop_reason: str = "end_turn") -> dict[str, Any]:
    if stop_reason != "end_turn":
        raise OutputSchemaError("OUTPUT_INCOMPLETE", "strict output requires an untruncated end_turn completion")
    try:
        if len(text.encode("utf-8")) > MAX_OUTPUT_BYTES:
            raise OutputSchemaError("OUTPUT_TOO_LARGE", "strict output exceeds 256 KiB")
    except UnicodeError:
        raise OutputSchemaError("OUTPUT_JSON_INVALID", "strict output contains invalid Unicode") from None

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def constant(_: str) -> Any:
        raise ValueError("nonfinite JSON")

    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, RecursionError):
        raise OutputSchemaError("OUTPUT_JSON_INVALID", "strict output is not a single finite JSON value with unique object keys") from None
    stack = [(value, 0)]
    count = 0
    while stack:
        item, depth = stack.pop()
        count += 1
        if count > 10000 or depth > 32:
            raise OutputSchemaError("OUTPUT_TOO_COMPLEX", "strict output exceeds depth 32 or 10000 values")
        if isinstance(item, float) and not math.isfinite(item):
            raise OutputSchemaError("OUTPUT_JSON_INVALID", "strict output contains a nonfinite number")
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
    if not Draft202012Validator(contract.schema).is_valid(value):
        raise OutputSchemaError("OUTPUT_SCHEMA_MISMATCH", "model output does not satisfy the frozen output schema")
    return contract.evidence() | {"status": "passed", "output_bytes": len(text.encode("utf-8"))}
