"""Source-only bounded execution/config roles. Never authorizes or repairs output."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from ai_contract import builder_literal_roles_v1 as persona

PROTOCOL = "builder-explicit-source-intent-roles-v1"
_FORBIDDEN = {"__proto__", "constructor", "prototype"}
# Exact finite forms, not a topic/negation classifier or arbitrary prose parser.
EXECUTION_GRAMMAR_VERSION = "finite-positive-mode-components-v2"
_AFFIRMATIVE = ("必须", "严格", "请", "需要", "要求", "希望", "明确")
_ACTIONS = ("使用", "采用", "选择", "配置", "读取", "查询")
_MODIFIERS = ("当前", "已经", "已", "验证", "通过", "完成", "完毕", "授权", "可用", "有权", "读取", "的")
_COMPONENTS = ("本地", "独立", "真实", "文本", "对话", "生成", "模型", "模板", "目录")
_FIXED_MODES = {
    "默认chat": "chat",
    "默认对话": "chat",
    "Mock对话": "chat",
    "mock对话": "chat",
    "chat默认模式": "chat",
    "当前执行配置": "keep",
    "执行配置": "keep",
    "RAG模板": "rag",
    "RAG生成模板": "rag",
    "知识检索生成模板": "rag",
    "standalone": "standalone",
    "chat": "chat",
    "keep": "keep",
    "rag": "rag",
}
_EXECUTION_HEAD = re.compile(r"(?:(?:" + "|".join(_AFFIRMATIVE) + r")\s*){0,3}(?:" + "|".join(_ACTIONS) + r")")


def _token(message, offset, choices):
    while offset < len(message) and message[offset].isspace():
        offset += 1
    value = next((v for v in sorted(choices, key=len, reverse=True) if message.startswith(v, offset)), None)
    return (value, offset + len(value)) if value else (None, offset)


def _mode_boundary(message, offset):
    if offset == len(message):
        return True
    return (
        message[offset].isspace()
        or message[offset] in "，。；;,:：!?！？\n"
        or any(message.startswith(v, offset) for v in ("并", "且", "然后", "用于", "用来", "以便"))
    )


def _mode_phrase(message, offset):
    """Only finite composable tokens; unknown tokens never select a family."""
    start = offset
    fixed, end = _token(message, offset, _FIXED_MODES)
    if fixed:
        return _FIXED_MODES[fixed] if _mode_boundary(message, end) else None, end, True
    modifiers = []
    while True:
        token, end = _token(message, offset, _MODIFIERS)
        if token is None:
            break
        modifiers.append(token)
        offset = end
    fixed, end = _token(message, offset, _FIXED_MODES)
    if fixed:
        return _FIXED_MODES[fixed] if _mode_boundary(message, end) else None, end, True
    components = []
    while True:
        token, end = _token(message, offset, _COMPONENTS)
        if token is None:
            break
        components.append(token)
        offset = end
    if not modifiers and not components:
        return None, start, False
    if len(components) != len(set(components)) or not _mode_boundary(message, offset):
        return None, offset, True
    parts = set(components)
    standalone = (
        ("模型" in parts and "目录" in parts)
        or (bool(parts & {"本地", "独立", "真实"}) and bool(parts & {"生成", "模型", "模板"}))
        or {"生成", "模板"}.issubset(parts)
    )
    return "standalone" if standalone else None, offset, True


_MODE_HEAD = re.compile(r"执行模式(?:必须|严格)?为\s*")
_CONFIG = re.compile(r"config[^\n=]*=\s*")
_CONFIG_DECL = re.compile(r"(?:完整)?(?:配置扩展|配置|config)(?:必须原样|必须完整|必须|严格原样|严格完整|严格|原样|完整)?(?:为|[：:])\s*")
_MODE_NAMES = {
    "standalone": "standalone",
    "独立本地生成": "standalone",
    "chat": "chat",
    "默认对话": "chat",
    "keep": "keep",
    "保持当前执行": "keep",
    "rag": "rag",
    "知识检索生成": "rag",
}


def _declared_mode(message, offset):
    while offset < len(message) and message[offset].isspace():
        offset += 1
    if offset < len(message) and message[offset] in persona._QUOTES:
        closing = persona._end(message, offset)
        if closing >= len(message) or not _mode_boundary(message, closing + 1):
            return None, closing
        text = message[offset + 1 : closing]
        if text in _MODE_NAMES:
            return _MODE_NAMES[text], closing + 1
        mode, end, applicable = _mode_phrase(text, 0)
        return (mode if applicable and not text[end:].strip() else None), closing + 1
    for name in sorted(_MODE_NAMES, key=len, reverse=True):
        end = offset + len(name)
        if message.startswith(name, offset) and _mode_boundary(message, end):
            return _MODE_NAMES[name], end
    mode, end, applicable = _mode_phrase(message, offset)
    return (mode if applicable else None), end


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _span(message, start, end):
    text = message[start:end]
    return {"start": start, "end": end, "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}


def _regions(message):
    data, invalid = [], []
    decoder = json.JSONDecoder()
    offset = 0
    while offset < len(message):
        fence = next((v for v in ("```", "~~~") if message.startswith(v, offset)), None)
        if fence:
            close = message.find(fence, offset + 3)
            end = len(message) if close < 0 else close + 3
            data.append((offset, end))
            offset = end
            continue
        if message[offset] in "{[":
            try:
                _, end = decoder.raw_decode(message, offset)
            except ValueError:
                end = persona._container_end(message, offset)
                invalid.append((offset, end))
            data.append((offset, end))
            offset = end
            continue
        if message[offset] in persona._QUOTES:
            end = min(len(message), persona._end(message, offset) + 1)
            data.append((offset, end))
            offset = end
            continue
        offset += 1
    return data, invalid


def _inside(position, regions):
    return any(start <= position < end for start, end in regions)


def _positive_prefix(message, start):
    clause = max((message.rfind(c, 0, start) for c in "，。；;\n"), default=-1) + 1
    return message[clause:start].strip() in {
        "",
        "请",
        "请将",
        "请设置",
        "设置",
        "将",
        "目标",
        "请创建并",
        "请创建Agent并",
        "通过模型目录",
        "请通过模型目录",
        "从模型目录",
        "请从模型目录",
        "请从已授权模型目录",
        "保留",
        "请保留",
        "合并",
        "请合并",
        "完整保留",
    }


def _strict_object(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result or key in _FORBIDDEN:
                raise ValueError("Invalid config key")
            result[key] = value
        return result

    def constant(_):
        raise ValueError("Nonfinite config")

    value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    if type(value) is not dict:
        raise ValueError("Config object required")

    def check(node, depth=0):
        if depth > 12:
            raise ValueError("Config depth")
        if isinstance(node, dict):
            for child in node.values():
                check(child, depth + 1)
        elif type(node) is float and not math.isfinite(node):
            raise ValueError("Nonfinite config")
        elif isinstance(node, list):
            for child in node:
                check(child, depth + 1)

    check(value)
    return value


def intent_scopes(message: str) -> dict:
    if type(message) is not str:
        raise ValueError("Source text required")
    data, invalid = _regions(message)
    execution = []
    bad_execution = False
    covered_until = -1
    for match in _EXECUTION_HEAD.finditer(message):
        if match.start() < covered_until or _inside(match.start(), data):
            continue
        mode, end, applicable = _mode_phrase(message, match.end())
        if not applicable:
            continue
        covered_until = end
        if mode is None or not _positive_prefix(message, match.start()):
            bad_execution = True
            continue
        execution.append({**_span(message, match.start(), end), "execution": mode})
    for head in _MODE_HEAD.finditer(message):
        if _inside(head.start(), data):
            continue
        mode, end = _declared_mode(message, head.end())
        if mode is None or not _positive_prefix(message, head.start()):
            bad_execution = True
            continue
        execution.append({**_span(message, head.start(), end), "execution": mode})
    if any(_EXECUTION_HEAD.search(message, a, b) or _MODE_HEAD.search(message, a, b) for a, b in invalid):
        bad_execution = True
    families = {v["execution"] for v in execution}
    execution_status = "malformed" if bad_execution else "absent" if not families else "unique" if len(families) == 1 else "ambiguous"
    assignments = []
    bad_config = False
    for match in _CONFIG.finditer(message):
        if _inside(match.start(), data):
            continue
        path_text = message[match.start() : match.end()].split("=", 1)[0].rstrip()
        if (match.start() > 0 and re.fullmatch("[A-Za-z0-9_.]", message[match.start() - 1])) or not re.fullmatch(
            r"config(?:\.[A-Za-z_][A-Za-z0-9_]*)*", path_text
        ):
            bad_config = True
            continue
        clause = max((message.rfind(c, 0, match.start()) for c in "，。；;\n"), default=-1) + 1
        prefix = message[clause : match.start()].strip()
        if prefix not in {"", "保留", "保持", "合并", "完整保留", "请保留", "请合并", "请设置", "设置"}:
            bad_config = True
            continue
        path = path_text.split(".")[1:]
        if any(v in _FORBIDDEN for v in path):
            bad_config = True
            continue
        start = match.end()
        try:
            _, end = json.JSONDecoder().raw_decode(message, start)
            _strict_object(message[start:end])
        except (ValueError, RecursionError):
            bad_config = True
            continue
        assignment = {
            **_span(message, start, end),
            "path": path,
            "path_span": _span(message, match.start(), match.start() + len(path_text)),
        }
        assignments.append(assignment)
    for match in _CONFIG_DECL.finditer(message):
        if _inside(match.start(), data):
            continue
        if not _positive_prefix(message, match.start()):
            bad_config = True
            continue
        start = match.end()
        try:
            _, end = json.JSONDecoder().raw_decode(message, start)
            _strict_object(message[start:end])
        except (ValueError, RecursionError):
            bad_config = True
            continue
        assignments.append({**_span(message, start, end), "path": [], "path_span": _span(message, match.start(), match.end())})
    if any(_CONFIG.search(message, a, b) or _CONFIG_DECL.search(message, a, b) for a, b in invalid):
        bad_config = True
    config_status = "malformed" if bad_config else "absent" if not assignments else "unique" if len(assignments) == 1 else "ambiguous"
    eligible_objects = []
    for start, end in data:
        if (start, end) in invalid:
            continue
        try:
            _strict_object(message[start:end])
        except (ValueError, RecursionError):
            continue
        eligible_objects.append(_span(message, start, end))
    result = {
        "protocol": PROTOCOL,
        "source_digest": hashlib.sha256(message.encode()).hexdigest(),
        "persona_scope": persona.persona_scope(message),
        "execution_scope": {
            "status": execution_status,
            "execution": next(iter(families)) if execution_status == "unique" else None,
            "source_ranges": execution,
        },
        "config_scope": {
            "status": config_status,
            "assignment": assignments[0] if config_status == "unique" else None,
            "source_ranges": assignments,
            "eligible_object_ranges": eligible_objects,
        },
    }
    return {**result, "scope_digest": _digest(result)}


def contract_digest():
    return _digest(
        {
            "protocol": PROTOCOL,
            "execution_grammar": EXECUTION_GRAMMAR_VERSION,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "persona_contract_digest": persona.contract_digest(),
            "config_semantics": "single-object-source-assignment-merge;multiple-clarify;no-outputrepair",
        }
    )
