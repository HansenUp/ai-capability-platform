"""Strict user-entered field/template commands. This is not an LLM or repair.

Parsing and field assembly are pure. Catalog observation, current authorization,
confirmation, saving and execution remain with the ordinary application gates.
"""
from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from dataclasses import dataclass
from typing import Literal

from .builder_contracts import DraftPayload, canonical_json

MAX_BYTES = 10000
MAX_DEPTH = 12
FIELDS = ("system_prompt", "model_alias", "harness", "config")
FORBIDDEN = {"__proto__", "constructor", "prototype"}
DEFAULT = {"system_prompt": "", "model_alias": "default-chat", "harness": None, "config": {}}


class ExplicitCommandError(ValueError):
    code = "BUILDER_EXPLICIT_COMMAND_INVALID"
    message = "Explicit command is invalid; use one complete supported command with strict JSON."

    def __init__(self):
        super().__init__(self.message)


@dataclass(frozen=True)
class ExplicitCommand:
    kind: Literal["set", "merge", "create_rag", "create_model"]
    field: str | None = None
    value_json: str | None = None
    filename: str | None = None
    mode: str | None = None
    profile_id: str | None = None

    @property
    def value(self):
        return None if self.value_json is None else json.loads(self.value_json)


def _safe(value, depth=0):
    if depth > MAX_DEPTH:
        raise ExplicitCommandError()
    if type(value) is dict:
        if any(type(key) is not str or key in FORBIDDEN for key in value):
            raise ExplicitCommandError()
        for key, child in value.items():
            key.encode("utf-8")
            _safe(child, depth + 1)
    elif type(value) is list:
        for child in value:
            _safe(child, depth + 1)
    elif type(value) is str:
        value.encode("utf-8")
    elif type(value) is float and not math.isfinite(value):
        raise ExplicitCommandError()
    elif value is not None and type(value) not in (str, int, float, bool):
        raise ExplicitCommandError()


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ExplicitCommandError()
        result[key] = value
    return result


def _constant(_):
    raise ExplicitCommandError()


def _decode(text):
    if type(text) is not str or len(text.encode()) > MAX_BYTES:
        raise ExplicitCommandError()
    value = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    _safe(value)
    return value


def _field_type(field, value):
    if field not in FIELDS:
        raise ExplicitCommandError()
    # Reuse the public full-Draft field constraints, including strict types.
    DraftPayload.model_validate({**DEFAULT, field: value})
    if field == "config" and type(value) is not dict:
        raise ExplicitCommandError()


def parse_command(message: str) -> ExplicitCommand | None:
    if type(message) is not str:
        raise ExplicitCommandError()
    text = message.strip()
    if not text.startswith(("/set", "/merge", "/create")):
        return None
    try:
        if len(message.encode()) > MAX_BYTES:
            raise ExplicitCommandError()
        match = re.fullmatch(r"/set\s+(system_prompt|model_alias|harness|config)\s+(.+)", text, re.DOTALL)
        if match:
            field, literal = match.groups()
            value = _decode(literal)
            _field_type(field, value)
            return ExplicitCommand("set", field=field, value_json=canonical_json(value))
        match = re.fullmatch(r"/merge\s+config\s+(.+)", text, re.DOTALL)
        if match:
            value = _decode(match[1])
            if type(value) is not dict:
                raise ExplicitCommandError()
            _field_type("config", value)
            return ExplicitCommand("merge", field="config", value_json=canonical_json(value))
        match = re.fullmatch(r"/create\s+model\s+(\S{1,128})", text)
        if match:
            return ExplicitCommand("create_model", profile_id=match[1])
        match = re.fullmatch(r"/create\s+rag\s+(.+)", text, re.DOTALL)
        if match:
            suffix = match[1]
            value, end = json.JSONDecoder(object_pairs_hook=_pairs, parse_constant=_constant).raw_decode(suffix)
            mode = re.fullmatch(r"\s+(keyword|neural_generation)", suffix[end:])
            if (type(value) is not str or not 5 <= len(value) <= 128
                    or re.fullmatch(r"[^/\\\x00-\x1f]+\.txt", value) is None or mode is None):
                raise ExplicitCommandError()
            _safe(value)
            return ExplicitCommand("create_rag", filename=value, mode=mode[1])
        raise ExplicitCommandError()
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ExplicitCommandError() from None


def _merge(old, new):
    if type(new) is not dict:
        return deepcopy(new)
    result = deepcopy(old) if type(old) is dict else {}
    for key, value in new.items():
        result[key] = _merge(result.get(key), value)
    return result


def apply_fields(cmd: ExplicitCommand, baseline: dict | None = None) -> tuple[DraftPayload, tuple[str, ...]]:
    """Apply only the user's explicit field input; never authorizes or commits."""
    try:
        if (not isinstance(cmd, ExplicitCommand) or cmd.kind not in {"set", "merge"}
                or cmd.filename is not None or cmd.mode is not None or cmd.profile_id is not None):
            raise ExplicitCommandError()
        source = DraftPayload.model_validate(deepcopy(DEFAULT if baseline is None else baseline)).model_dump(mode="json")
        value = _decode(cmd.value_json)
        if cmd.kind == "set":
            _field_type(cmd.field, value)
            result = {**deepcopy(source), cmd.field: deepcopy(value)}
        else:
            if cmd.field != "config" or type(value) is not dict:
                raise ExplicitCommandError()
            result = deepcopy(source)
            result["config"] = _merge(source["config"], value)
        # Budget applies to the new explicit input, not untouched historical
        # fields. Existing opaque/large baseline data is never silently removed.
        draft = DraftPayload.model_validate(result)
        changed = tuple(field for field in FIELDS if canonical_json(result[field]) != canonical_json(source[field]))
        return draft, changed
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ExplicitCommandError() from None
