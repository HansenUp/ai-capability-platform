"""Reversible JSON sharing for prompt data, never an instruction interpreter.

Only repeated complete JSON values are interned; no substring shortening,
truncation, data-key deletion or answer repair. Reserved literal objects escape.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

VERSION = "builder-prompt-shared-json-v1"
MIN_BYTES = 32
MAX_BYTES = 1048576
REF = "$r"
LITERAL = "$l"


def canonical(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(text.encode()) > MAX_BYTES:
        raise ValueError("Full prompt data exceeds sharing byte budget")
    return text


def pack(value, *, protected_paths=()):
    """Intern repeated full subtrees; typed JSON equality is canonical bytes."""
    counts = Counter()

    def count(node, depth=0):
        if depth > 64:
            raise ValueError("Prompt data exceeds nesting budget")
        key = canonical(node)
        if len(key.encode()) >= MIN_BYTES:
            counts[key] += 1
        if type(node) is dict:
            if any(type(k) is not str for k in node):
                raise ValueError("JSON string keys required")
            for child in node.values():
                count(child, depth + 1)
        elif type(node) is list:
            for child in node:
                count(child, depth + 1)
        elif node is not None and type(node) not in (str, int, float, bool):
            raise ValueError("Plain JSON data required")

    count(value)
    protected_paths = {tuple(path) for path in protected_paths}
    pool, indices = [], {}

    def encode(node, definition=False, path=()):
        key = canonical(node)
        if not definition and path not in protected_paths and counts[key] > 1:
            if key not in indices:
                index = len(pool)
                indices[key] = index
                pool.append(None)
                pool[index] = encode(node, True, path)
            return {REF: indices[key]}
        if type(node) is dict:
            result = {k: encode(node[k], path=(*path, k)) for k in sorted(node)}
            return {LITERAL: result} if set(node) in ({REF}, {LITERAL}) else result
        if type(node) is list:
            return [encode(v, path=(*path, index)) for index, v in enumerate(node)]
        return deepcopy(node)

    result = {"encoding": VERSION, "pool": pool, "roots": encode(value)}
    # Python evaluates dict fields left-to-right: pool is the same growing list.
    if canonical(unpack(result)) != canonical(value):
        raise ValueError("Shared projection did not round-trip")
    return result


def unpack(value):
    if (
        type(value) is not dict
        or set(value) != {"encoding", "pool", "roots"}
        or value["encoding"] != VERSION
        or type(value["pool"]) is not list
    ):
        raise ValueError("Unknown shared prompt encoding")
    pool = value["pool"]
    active = set()
    cache = {}

    def decode(node, literal=False, depth=0):
        if depth > 128:
            raise ValueError("Shared reference depth exceeds budget")
        if type(node) is dict:
            if not literal and set(node) == {REF}:
                index = node[REF]
                if type(index) is not int or not 0 <= index < len(pool) or index in active:
                    raise ValueError("Invalid shared reference")
                if index not in cache:
                    active.add(index)
                    cache[index] = decode(pool[index], depth=depth + 1)
                    active.remove(index)
                return deepcopy(cache[index])
            if not literal and set(node) == {LITERAL}:
                if type(node[LITERAL]) is not dict:
                    raise ValueError("Invalid escaped JSON object")
                return decode(node[LITERAL], literal=True, depth=depth + 1)
            return {k: decode(v, depth=depth + 1) for k, v in node.items()}
        if type(node) is list:
            return [decode(v, depth=depth + 1) for v in node]
        return deepcopy(node)

    result = decode(value["roots"])
    canonical(result)
    return result


def contract_digest():
    return hashlib.sha256(
        canonical(
            {
                "version": VERSION,
                "minimum_shared_bytes": MIN_BYTES,
                "max_bytes": MAX_BYTES,
                "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            }
        ).encode()
    ).hexdigest()
