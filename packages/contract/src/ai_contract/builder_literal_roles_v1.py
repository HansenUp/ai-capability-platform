"""Deterministic source-only literal roles; no output repair or authorization."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

CONTRACT = "explicit-persona-source-role-v2"
_POSITIVE_MODIFIERS = (
    "严格逐字",
    "必须原样",
    "必须逐字",
    "必须完整",
    "严格原样",
    "严格完整",
    "必须",
    "严格",
    "逐字",
    "原样",
    "完整",
)
_MARKER = re.compile(
    r"(?:(?:人设|系统提示词)(?:" + "|".join(_POSITIVE_MODIFIERS) + r")?为|persona\s+verbatim\s*[:=])\s*",
    re.IGNORECASE,
)
_QUOTES = {"“": "”", "「": "」", '"': '"'}


def _end(message: str, start: int) -> int:
    offset = start + 1
    while offset < len(message):
        if message[offset] == _QUOTES[message[start]]:
            backslashes, preceding = 0, offset - 1
            while preceding > start and message[preceding] == "\\":
                backslashes += 1
                preceding -= 1
            if message[start] != '"' or backslashes % 2 == 0:
                return offset
        offset += 1
    return len(message)


def _container_end(message: str, start: int) -> int:
    stack = [message[start]]
    offset = start + 1
    while offset < len(message):
        char = message[offset]
        if char in _QUOTES:
            offset = _end(message, offset) + 1
            continue
        if char in "{[":
            stack.append(char)
        elif char in "}]":
            if not stack or (stack[-1], char) not in {("{", "}"), ("[", "]")}:
                return len(message)
            stack.pop()
            if not stack:
                return offset + 1
        offset += 1
    return len(message)


def persona_scope(message: str) -> dict:
    """Keep original source ranges/text exactly, including whitespace/escapes.

    Only unquoted explicit declarations take a role. Marker-like data inside
    quoted material (including JSON keys/string values) never creates a role.
    Multiple declarations are ambiguous even if their text happens to match.
    """
    if type(message) is not str:
        raise ValueError("Literal role source must be text")
    data_ranges, quoted, invalid_containers = [], [], []
    decoder = json.JSONDecoder()
    offset = 0
    # One lexical pass: quoted/JSON fence-like data cannot open a code fence,
    # and quotes inside a real fenced example cannot mask later declarations.
    while offset < len(message):
        fence = next((v for v in ("```", "~~~") if message.startswith(v, offset)), None)
        if fence:
            closing = message.find(fence, offset + len(fence))
            end = len(message) if closing == -1 else closing + len(fence)
            data_ranges.append((offset, end))
            offset = end
            continue
        if message[offset] in "{[":
            try:
                _, end = decoder.raw_decode(message, offset)
                data_ranges.append((offset, end))
                offset = end
                continue
            except ValueError:
                end = _container_end(message, offset)
                invalid_containers.append((offset, end))
                data_ranges.append((offset, end))
                offset = end
                continue
        if message[offset] in _QUOTES:
            end = _end(message, offset)
            quoted.append((offset, end))
            offset = end + 1
        else:
            offset += 1
    ranges, malformed = [], any(_MARKER.search(message, start, end) for start, end in invalid_containers)
    for match in _MARKER.finditer(message):
        if any(start <= match.start() < end for start, end in data_ranges) or any(start < match.start() <= end for start, end in quoted):
            continue
        # Bounded declaration syntax, not a natural-language negation classifier.
        # Arbitrary lead-in/example/negative prose cannot silently acquire a role.
        clause_start = max((message.rfind(c, 0, match.start()) for c in "，。；;\n"), default=-1) + 1
        prefix = message[clause_start : match.start()].strip()
        if prefix not in {"", "请", "请将", "请设置", "设置", "将", "目标"}:
            malformed = True
            continue
        opening = match.end()
        if opening >= len(message) or message[opening] not in _QUOTES:
            malformed = True
            continue
        closing = _end(message, opening)
        if (
            closing == len(message)
            or closing == opening + 1
            or (message[opening] != '"' and message[opening] in message[opening + 1 : closing])
        ):
            malformed = True
            continue
        text = message[opening + 1 : closing]
        if not text.strip():
            malformed = True
            continue
        ranges.append({"start": opening + 1, "end": closing, "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()})
    result = {
        "contract": CONTRACT,
        "status": "malformed" if malformed else "absent" if not ranges else "unique" if len(ranges) == 1 else "ambiguous",
        "ranges": ranges,
        "message_digest": hashlib.sha256(message.encode()).hexdigest(),
    }
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {**result, "scope_digest": hashlib.sha256(encoded.encode()).hexdigest()}


def contract_digest() -> str:
    """Pin this exact deterministic parser implementation, independently of data."""
    value = {"contract": CONTRACT, "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
