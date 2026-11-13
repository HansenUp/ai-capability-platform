"""Finite explicit human tool declarations. Parsing never grants tool access."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ai_contract import builder_configuration_roles_v1 as lexical

PROTOCOL = "builder-human-tool-declaration-v2"
GRAMMAR = {
    "heads": ["工具模式为", "工具配置为", "仅使用工具"],
    "modes": ["none", "inherit", "keep", "selected"],
    "selected": "strict JSON array of exact names after selected, or strict mode/names object",
    "top_level_only": True,
    "max_source_chars": 20000,
    "max_names": 2,
}
MODE_LABELS = {
    "none": "none",
    "无": "none",
    "无工具": "none",
    "不配置": "none",
    "不使用": "none",
    "inherit": "inherit",
    "继承默认": "inherit",
    "使用默认": "inherit",
    "keep": "keep",
    "保留当前": "keep",
    "保持原样": "keep",
    "selected": "selected",
    "指定": "selected",
}
HEAD = re.compile(
    r"(?P<typed>(?:业务)?工具(?:模式|配置)?(?:设置为|设为|为|是|[:：]))"
    r"|(?P<none>(?:不要|无需|不必|不)(?:配置|使用|预装)(?:任何)?(?:业务)?工具)"
    r"|(?P<inherit>继承(?:当前|系统)?默认(?:业务)?工具)"
    r"|(?P<keep>保留(?:当前|原有)(?:业务)?工具)"
    r"|(?P<selected>(?:仅|只|明确)?使用(?:指定的)?(?:业务)?工具|(?:明确)?(?:指定|选择)(?:业务)?工具(?:为|是|[:：])?|(?:业务)?工具(?:仅限|限定为|指定为))"
)
NAME_LIST = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*(?:\s*(?:[、,，]|和|及)\s*[A-Za-z_][A-Za-z0-9_.-]*)*")


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def contract_digest():
    return _digest(
        {
            "protocol": PROTOCOL,
            "grammar": GRAMMAR,
            "lexical_contract": lexical.contract_digest(),
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
    )


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result or key in {"__proto__", "constructor", "prototype"}:
            raise ValueError("Invalid declaration key")
        result[key] = value
    return result


DECODER = json.JSONDecoder(object_pairs_hook=_pairs, parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON")))


def _request(value):
    if type(value) is not dict or value.get("mode") not in GRAMMAR["modes"]:
        raise ValueError("Invalid tool declaration")
    if value["mode"] != "selected":
        if set(value) != {"mode"}:
            raise ValueError("Unexpected declaration field")
        return value
    names = value.get("names")
    if set(value) != {"mode", "names"} or type(names) is not list or not 1 <= len(names) <= 2:
        raise ValueError("Explicit names required")
    if any(type(name) is not str or not name.strip() or len(name) > 128 for name in names) or len(set(names)) != len(names):
        raise ValueError("Invalid exact names")
    return value


def tool_declaration(source: str) -> dict:
    if type(source) is not str or len(source) > GRAMMAR["max_source_chars"]:
        raise ValueError("Bounded original human source required")
    data, invalid = lexical._regions(source)
    items, malformed = [], False
    for match in HEAD.finditer(source):
        if lexical._inside(match.start(), data):
            if lexical._inside(match.start(), invalid):
                malformed = True
            continue
        if not lexical._positive_prefix(source, match.start()):
            malformed = True
            continue
        start = match.end()
        while start < len(source) and source[start].isspace():
            start += 1
        try:
            if match.lastgroup in {"none", "inherit", "keep"}:
                request, end = {"mode": match.lastgroup}, match.end()
            elif match.lastgroup == "selected":
                while start < len(source) and source[start] in " :：\t":
                    start += 1
                if source.startswith("[", start):
                    names, end = DECODER.raw_decode(source, start)
                else:
                    names_match = NAME_LIST.match(source, start)
                    if names_match is None:
                        raise ValueError("Exact tool names required")
                    end = names_match.end()
                    names = re.split(r"\s*(?:[、,，]|和|及)\s*", names_match.group())
                request = {"mode": "selected", "names": names}
            elif source.startswith("{", start):
                request, end = DECODER.raw_decode(source, start)
            else:
                label = next((v for v in sorted(MODE_LABELS, key=len, reverse=True) if source.startswith(v, start)), None)
                if label is None:
                    raise ValueError("Unknown tool mode")
                mode, end = MODE_LABELS[label], start + len(label)
                if end < len(source) and source[end].isascii() and (source[end].isalnum() or source[end] in "_-/"):
                    raise ValueError("Partial mode token")
                request = {"mode": mode}
                if mode == "selected":
                    while end < len(source) and source[end] in " :：\t":
                        end += 1
                    names, end = DECODER.raw_decode(source, end)
                    request["names"] = names
            request = _request(request)
            if end < len(source) and source[end] not in "，。；;\n \t":
                raise ValueError("Unexpected declaration suffix")
            items.append({"request": request, "span": {"start": match.start(), "end": end, "text": source[match.start() : end]}})
        except (ValueError, TypeError):
            malformed = True
    status = "malformed" if malformed else "ambiguous" if len(items) > 1 else "unique" if items else "absent"
    return {
        "protocol": PROTOCOL,
        "source_digest": hashlib.sha256(source.encode()).hexdigest(),
        "status": status,
        "items": items,
        "selection_is_authorization": False,
    }


CONFIGURATION_ROLE_PROTOCOL = "builder-joint-human-configuration-roles-v3"


def intent_scopes(source: str) -> dict:
    """Coordinate exclusive tool/config roles without altering original text.

    Persona/execution retain the immutable role helper. The small configuration
    scanner is its same finite grammar with validated tool spans excluded from
    generic config heads and eligible object ranges. No masking or rewritten
    source is supplied to either helper or compiler.
    """
    original = lexical.intent_scopes(source)
    declaration = tool_declaration(source)
    persona = _persona_scope(source, original["persona_scope"])
    original = {**original, "execution_scope": execution_scope(source)}
    parameters = execution_parameter_scope(source)
    simple = declaration["status"] == "absent" and persona == original["persona_scope"] and parameters["status"] == "absent"
    excluded = [(v["span"]["start"], v["span"]["end"]) for v in declaration["items"]] if declaration["status"] == "unique" else []
    message = source
    data, invalid = lexical._regions(source)
    assignments = []
    bad_config = False
    # Inspect every potential start BEFORE greedy matching. A match beginning
    # inside JSON/quotes/fences must not consume a later top-level assignment.
    # Keep the existing broad head/path checks: invalid outer paths must still
    # fail closed rather than exposing their inner objects as fallback values.
    for head in re.finditer(r"(?=config)", message):
        if lexical._inside(head.start(), data) or lexical._inside(head.start(), excluded):
            continue
        match = lexical._CONFIG.match(message, head.start())
        if match is None:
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
        if any(v in lexical._FORBIDDEN for v in path):
            bad_config = True
            continue
        start = match.end()
        try:
            _, end = json.JSONDecoder().raw_decode(message, start)
            lexical._strict_object(message[start:end])
        except (ValueError, RecursionError):
            bad_config = True
            continue
        assignment = {
            **lexical._span(message, start, end),
            "path": path,
            "path_span": lexical._span(message, match.start(), match.start() + len(path_text)),
        }
        assignments.append(assignment)
    for match in lexical._CONFIG_DECL.finditer(message):
        if lexical._inside(match.start(), data) or lexical._inside(match.start(), excluded):
            continue
        if not lexical._positive_prefix(message, match.start()):
            bad_config = True
            continue
        start = match.end()
        try:
            _, end = json.JSONDecoder().raw_decode(message, start)
            lexical._strict_object(message[start:end])
        except (ValueError, RecursionError):
            bad_config = True
            continue
        assignments.append(
            {**lexical._span(message, start, end), "path": [], "path_span": lexical._span(message, match.start(), match.end())}
        )
    if any(lexical._CONFIG.search(message, a, b) or lexical._CONFIG_DECL.search(message, a, b) for a, b in invalid):
        bad_config = True
    config_status = "malformed" if bad_config else "absent" if not assignments else "unique" if len(assignments) == 1 else "ambiguous"
    eligible_objects = []
    for start, end in data:
        if (start, end) in invalid or any(a <= start < end <= b for a, b in excluded):
            continue
        try:
            lexical._strict_object(message[start:end])
        except (ValueError, RecursionError):
            continue
        eligible_objects.append(lexical._span(message, start, end))
    if declaration["status"] in {"malformed", "ambiguous"}:
        config_status = "malformed"
    config_scope = {
        "status": config_status,
        "assignment": assignments[0] if config_status == "unique" else None,
        "source_ranges": assignments,
        "eligible_object_ranges": eligible_objects,
    }
    if simple:
        # The legacy scope shape is preserved, but never reuse its lossy scan.
        result = {**original, "protocol": CONFIGURATION_ROLE_PROTOCOL, "config_scope": config_scope}
        result["scope_digest"] = _digest({k: v for k, v in result.items() if k != "scope_digest"})
        return result
    result = {k: v for k, v in original.items() if k != "scope_digest"}
    result.update(
        protocol=CONFIGURATION_ROLE_PROTOCOL,
        persona_scope=persona,
        execution_parameter_scope=parameters,
        exclusive_tool_ranges=[{"start": a, "end": b} for a, b in excluded],
        tool_declaration_status=declaration["status"],
        config_scope=config_scope,
    )
    return {**result, "scope_digest": _digest(result)}


_PERSONA_HEAD = re.compile(
    r"(?:请把|请将)?(?:人设|系统提示词|系统提示|角色设定|system_prompt)\s*"
    r"(?:(?:严格逐字|必须原样|必须逐字|必须完整|严格原样|严格完整|必须|严格|逐字|原样|完整)?"
    r"(?:设置为|设为|保存为|保留为|为|是)|(?:请完整保留为)|[:：=])\s*",
    re.IGNORECASE,
)
_PARAMETER_HEAD = re.compile(r"(?P<field>模型别名|model_alias|执行器|harness)(?:字段)?\s*(?:设置为|设为|为|是|[:：=])\s*", re.IGNORECASE)


def _persona_scope(source, original):
    data, invalid = lexical._regions(source)
    ranges, malformed = [], False
    for head in _PERSONA_HEAD.finditer(source):
        if lexical._inside(head.start(), data):
            if lexical._inside(head.start(), invalid):
                malformed = True
            continue
        if not lexical._positive_prefix(source, head.start()):
            malformed = True
            continue
        opening = head.end()
        if opening >= len(source) or source[opening] not in lexical.persona._QUOTES:
            malformed = True
            continue
        closing = lexical.persona._end(source, opening)
        if (
            closing == len(source)
            or closing == opening + 1
            or (source[opening] != '"' and source[opening] in source[opening + 1 : closing])
        ):
            malformed = True
            continue
        text = source[opening + 1 : closing]
        if not text.strip():
            malformed = True
            continue
        ranges.append(lexical._span(source, opening + 1, closing))
    # Old-only English declarations and their rejection behavior remain intact.
    if not ranges and not malformed:
        return original
    for item in original["ranges"]:
        if not any(v["start"] == item["start"] and v["end"] == item["end"] for v in ranges):
            ranges.append(item)
    malformed = malformed or original["status"] == "malformed"
    value = {
        "contract": "builder-joint-explicit-persona-role-v1",
        "status": "malformed" if malformed else "unique" if len(ranges) == 1 else "ambiguous",
        "ranges": ranges,
        "message_digest": hashlib.sha256(source.encode()).hexdigest(),
    }
    return {**value, "scope_digest": _digest(value)}


def execution_parameter_scope(source: str) -> dict:
    """Recognize explicit independent selectors, without choosing or writing one.

    Current native family must clarify these unsupported independent slots;
    configuration/quoted/example data never becomes a root alias or harness.
    """
    if type(source) is not str or len(source) > GRAMMAR["max_source_chars"]:
        raise ValueError("Bounded original source required")
    data, invalid = lexical._regions(source)
    items, malformed = [], False
    for head in _PARAMETER_HEAD.finditer(source):
        if head.start() and re.fullmatch(r"[A-Za-z0-9_.]", source[head.start() - 1]):
            continue  # Not a root field: foo.model_alias/config.harness etc.
        if lexical._inside(head.start(), data):
            malformed = malformed or lexical._inside(head.start(), invalid)
            continue
        if not lexical._positive_prefix(source, head.start()):
            malformed = True
            continue
        field = "model_alias" if head["field"].lower() in {"模型别名", "model_alias"} else "harness"
        start = head.end()
        try:
            if start < len(source) and source[start] in {"“", "「"}:
                closing = lexical.persona._end(source, start)
                if closing == len(source) or source[start] in source[start + 1 : closing]:
                    raise ValueError("Unclosed selector literal")
                value, end = source[start + 1 : closing], closing + 1
            elif source.startswith(('"', "null", "true", "false"), start) or (start < len(source) and source[start] in "-0123456789"):
                value, end = DECODER.raw_decode(source, start)
            else:
                token = re.match(r"[A-Za-z_][A-Za-z0-9_.:/-]*", source[start:])
                if token is None:
                    raise ValueError("Exact selector literal required")
                value, end = token.group(), start + token.end()
            if value is None:
                if field != "harness":
                    raise ValueError("Alias cannot be null")
            elif type(value) is not str or not value.strip() or len(value) > (64 if field == "model_alias" else 32):
                raise ValueError("Invalid selector literal")
            if value is not None:
                value.encode("utf-8", "strict")
            if end < len(source) and source[end] not in "，。；;\n \t":
                raise ValueError("Unexpected selector suffix")
            items.append({"field": field, "value": value, "span": lexical._span(source, start, end)})
        except (ValueError, TypeError, UnicodeError):
            malformed = True
    status = "malformed" if malformed else "absent" if not items else "unique" if len(items) == 1 else "ambiguous"
    value = {
        "protocol": "builder-independent-execution-parameter-source-v1",
        "source_digest": hashlib.sha256(source.encode()).hexdigest(),
        "status": status,
        "items": items,
        "selection_is_authorization": False,
        "lowering_supported": False,
    }
    return {**value, "scope_digest": _digest(value)}


GRAMMAR.update(
    mode_labels=MODE_LABELS,
    head_components={
        "typed": "[业务]工具[模式|配置]设置为|设为|为|是|冒号",
        "none": "不|不要|无需|不必 + 配置|使用|预装 + [任何][业务]工具",
        "inherit": "继承[当前|系统]默认[业务]工具",
        "keep": "保留当前|原有[业务]工具",
        "selected": "[仅|只|明确]使用[指定的][业务]工具; 指定|选择[业务]工具[为|是|冒号]; [业务]工具仅限|限定为|指定为",
    },
    persona_heads=["人设", "系统提示词", "系统提示", "角色设定", "system_prompt"],
    independent_execution_parameters=(
        "model_alias/模型别名 and harness/执行器 are exact source selectors; this native family must clarify, never default over them"
    ),
)


EXECUTION_GRAMMAR_VERSION = "finite-positive-mode-components-v3"


def execution_scope(source: str, *, excluded_ranges=()) -> dict:
    """Finite positive declarations on original coordinates; no rewriting."""
    data, invalid = lexical._regions(source)
    data = [*data, *excluded_ranges]
    items, malformed, covered = [], False, -1
    for head in lexical._EXECUTION_HEAD.finditer(source):
        if head.start() < covered or lexical._inside(head.start(), data):
            continue
        offset = head.end()
        # A model family followed by an explicit execution-kind suffix.
        mode, end, applicable = lexical._mode_phrase(source, offset)
        if mode is None:
            for word, family in lexical._FIXED_MODES.items():
                start = offset
                while start < len(source) and source[start].isspace():
                    start += 1
                for suffix in ("执行方式", "执行模式"):
                    token = word + suffix
                    if source.startswith(token, start) and lexical._mode_boundary(source, start + len(token)):
                        mode, end, applicable = family, start + len(token), True
            # Text-generation mode is the same bounded family as template.
            components, at = [], offset
            while True:
                token, finish = lexical._token(source, at, (*lexical._MODIFIERS, *lexical._COMPONENTS, "模式"))
                if token is None:
                    break
                components.append(token)
                at = finish
            if "模式" in components and {"本地", "独立", "生成"}.issubset(components) and lexical._mode_boundary(source, at):
                mode, end, applicable = "standalone", at, True
        if not applicable:
            continue
        covered = end
        if mode is None or not lexical._positive_prefix(source, head.start()):
            malformed = True
        else:
            items.append({**lexical._span(source, head.start(), end), "execution": mode})
    for head in lexical._MODE_HEAD.finditer(source):
        if lexical._inside(head.start(), data):
            continue
        mode, end = lexical._declared_mode(source, head.end())
        if mode is None or not lexical._positive_prefix(source, head.start()):
            malformed = True
        else:
            items.append({**lexical._span(source, head.start(), end), "execution": mode})
    if any(lexical._EXECUTION_HEAD.search(source, a, b) or lexical._MODE_HEAD.search(source, a, b) for a, b in invalid):
        malformed = True
    families = {item["execution"] for item in items}
    status = "malformed" if malformed else "absent" if not families else "unique" if len(families) == 1 else "ambiguous"
    return {"status": status, "execution": next(iter(families)) if status == "unique" else None, "source_ranges": items}
