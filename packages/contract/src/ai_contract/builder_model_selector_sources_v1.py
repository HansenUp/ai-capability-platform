"""Versioned literal model/harness selectors; no authorization or output repair.

Original human declarations select current compatible descriptors. This module
never saves, discovers resources, executes a model or invents alias/harness values.
Old v6 source/compiler contracts remain unchanged.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_configuration_roles_v1 as lexical
from ai_contract import builder_configuration_roles_v2 as roles
from ai_contract import builder_human_sources_v1 as humans

PROTOCOL = "builder-human-model-selector-sources-v1"
CATALOG_PROTOCOL = "builder-current-model-selector-choices-v1"
SOURCE_SELECTION_PROTOCOL = "builder-human-model-selector-selection-v1"
CHOICE_SELECTION_PROTOCOL = "builder-current-model-selector-selection-v1"
FIELDS = ("model_alias", "harness")
MAX_MESSAGE_CHARS = 20000
FIELD = r"(?:model_alias|harness|模型别名|执行器)"
LEXEME = r"[A-Za-z_][A-Za-z0-9_.:/-]*"
VALUE = r'(?:(?:"(?:[^"\\]|\\.)*")|(?:“[^”]*”)|(?:「[^」]*」)|' + LEXEME + r")"
HEAD = re.compile(r"(?P<field>" + FIELD + r")\s*(?:设置为|设为|指定为|采用|选择|使用|取|为|是|=|[:：])\s*", re.I)
TAIL = re.compile(
    r"(?:(?:把|将|使用|选择|采用|用|use|choose)\s*)?(?P<value>" + VALUE + r")\s*"
    r"(?:作为|用作|设为|设置为|指定为|当作|为|as)\s*(?P<field>" + FIELD + r")(?![A-Za-z0-9_.])",
    re.I,
)
DIRECT_HEAD = re.compile(r"(?P<field>模型别名|执行器)\s*(?P<value>" + VALUE + r")", re.I)
DIRECT_TAIL = re.compile(
    r"(?:选用|采用|使用|选择|用)\s*(?P<value>" + VALUE + r")\s*(?P<field>模型别名|执行器)", re.I
)
FIELD_LEXEME = re.compile(FIELD + r"(?![A-Za-z0-9_.])", re.I)
JSON_VALUE = json.JSONDecoder()
JOINS = {"", "并", "并且", "且", "同时", "以及", "和", "、"}


class SelectorError(ValueError):
    code = "BUILDER_MODEL_SELECTOR_SOURCE_INVALID"


class ClarificationRequired(SelectorError):
    code = "BUILDER_MODEL_SELECTOR_SOURCE_CLARIFICATION_REQUIRED"


class UnsupportedSelection(SelectorError):
    code = "BUILDER_MODEL_SELECTOR_COMBINATION_UNSUPPORTED"


def _same(first, second):
    return humans.canonical(first) == humans.canonical(second)


def _root(message, start):
    return start == 0 or re.fullmatch(r"[A-Za-z0-9_.]", message[start - 1]) is None


def _positive(message, start, consumed):
    if lexical._positive_prefix(message, start):
        return True
    clause = max((message.rfind(c, 0, start) for c in "，。；;\n"), default=-1) + 1
    if message[clause:start].strip() in {
        "把",
        "请把",
        "请采用",
        "请使用",
        "采用",
        "使用",
        "请指定",
        "指定",
        "并",
        "并且",
        "同时",
        "并将",
        "并把",
        "同时将",
    }:
        return True
    prior = [end for _, end in consumed if clause <= end <= start]
    return bool(prior) and message[max(prior) : start].strip() in JOINS


def _span(message, start, end):
    value = message[start:end]
    return {"start": start, "end": end, "text": value, "sha256": hashlib.sha256(value.encode()).hexdigest()}


def _value(message, start):
    if start >= len(message):
        raise SelectorError("Complete selector literal required")
    if message[start] in {"“", "「"}:
        end = lexical.persona._end(message, start)
        if end == len(message) or message[start] in message[start + 1 : end]:
            raise SelectorError("Complete selector quote required")
        return message[start + 1 : end], end + 1
    if message[start] in '"{[' or message.startswith(("null", "true", "false"), start) or message[start] in "-0123456789":
        try:
            value, end = JSON_VALUE.raw_decode(message, start)
        except ValueError as exc:
            raise SelectorError("Strict selector literal required") from exc
        return value, end
    token = re.match(LEXEME, message[start:])
    if token is None:
        raise SelectorError("Selector literal required")
    return token.group(), start + token.end()


def _typed(field, value):
    if value is None:
        if field != "harness":
            raise SelectorError("Model alias cannot be null")
    elif type(value) is not str or not value.strip() or len(value) > (64 if field == "model_alias" else 32):
        raise SelectorError("Typed selector value invalid")
    if type(value) is str:
        value.encode("utf-8", "strict")
    return value


def selector_declarations(message):
    """Finite field-before/value-before syntax, preserving both literal ranges.

    Different fields form one conjunction; repeated declarations of the same
    field remain ambiguous even when their values agree. No first/last wins.
    """
    if type(message) is not str or len(message) > MAX_MESSAGE_CHARS:
        raise SelectorError("Bounded original human text required")
    message.encode("utf-8", "strict")
    data, invalid = lexical._regions(message)
    events = [(m.start(), "head", m) for m in HEAD.finditer(message)]
    events.extend((m.start(), "tail", m) for m in TAIL.finditer(message))
    events.extend((m.start(), "direct_head", m) for m in DIRECT_HEAD.finditer(message))
    events.extend((m.start(), "tail", m) for m in DIRECT_TAIL.finditer(message))
    events.sort(key=lambda row: (row[0], row[1]))
    items, consumed, covered_fields, malformed = [], [], set(), False
    for start, kind, match in events:
        field_at = match.start("field")
        if not _root(message, field_at) and not (kind == "tail" and _root(message, start)):
            continue
        if lexical._inside(field_at, data):
            malformed = malformed or lexical._inside(field_at, invalid)
            continue
        if any(a <= field_at < b for a, b in consumed):
            continue
        covered_fields.add(field_at)
        if not _positive(message, start, consumed):
            malformed = True
            continue
        field = "model_alias" if match["field"].lower() in {"model_alias", "模型别名"} else "harness"
        try:
            value_at = match.end() if kind == "head" else match.start("value")
            value, value_end = _value(message, value_at)
            end = value_end if kind in {"head", "direct_head"} else match.end()
            if kind in {"tail", "direct_head"} and value_end != match.end("value"):
                raise SelectorError("Whole literal required")
            if kind in {"head", "direct_head"} and end < len(message) and message[end] not in "，。；;\n \t、且并和!！?？":
                raise SelectorError("Whole selector lexeme required")
            # A root quoted argument is allowed; a value nested in opaque data is
            # not lifted just because a later field word happens to be outside.
            if any(a <= value_at < b and not (a == value_at and b == value_end) for a, b in data):
                raise SelectorError("Selector literal is nested data")
            item = {
                "field": field,
                "value": _typed(field, value),
                "declaration_span": _span(message, start, end),
                "value_span": _span(message, value_at, value_end),
            }
            items.append(item)
            consumed.append((start, end))
        except (SelectorError, UnicodeError):
            malformed = True
    for match in FIELD_LEXEME.finditer(message):
        at = match.start()
        if at in covered_fields or not _root(message, at):
            continue
        if lexical._inside(at, invalid):
            malformed = True
    status = (
        "malformed"
        if malformed
        else "absent"
        if not items
        else "ambiguous"
        if any(sum(v["field"] == field for v in items) > 1 for field in FIELDS)
        else "unique"
    )
    value = {
        "protocol": PROTOCOL,
        "source_digest": hashlib.sha256(message.encode()).hexdigest(),
        "status": status,
        "items": items,
        "selection_is_authorization": False,
        "postprocessing_repair": False,
    }
    return {**value, "scope_digest": humans.digest(value)}


def source_catalog(bundle):
    """Only the original eligible humans, never assistant output or a crop."""
    owned = humans.source_catalog(bundle)
    items, statuses, mode_scopes = [], [], []
    for source in owned["items"]:
        declaration = selector_declarations(source["message"])
        statuses.append(declaration["status"])
        mode = execution_scope(source["message"])
        if mode["status"] != "absent":
            mode_scopes.append({"source_ref": source["source_ref"], "turn_id": source["turn_id"], **mode})
        for item in declaration["items"]:
            value = {
                **deepcopy(item),
                "source_ref": source["source_ref"],
                "turn_id": source["turn_id"],
                "turn_input_digest": source["turn_input_digest"],
                "bundle_digest": bundle["bundle_digest"],
                "source_digest": declaration["source_digest"],
                "declaration_digest": declaration["scope_digest"],
            }
            items.append({**value, "field_ref": humans.digest(value)[:16]})
    if len({v["field_ref"] for v in items}) != len(items):
        raise SelectorError("Selector field reference collision")
    status = (
        "malformed"
        if "malformed" in statuses
        else "absent"
        if not items
        else "ambiguous"
        if any(sum(v["field"] == field for v in items) > 1 for field in FIELDS)
        else "unique"
    )
    mode_status = (
        "malformed"
        if any(v["status"] == "malformed" for v in mode_scopes)
        else "ambiguous"
        if len(mode_scopes) > 1 or any(v["status"] == "ambiguous" for v in mode_scopes)
        else "unique"
        if mode_scopes
        else "absent"
    )
    value = {
        "protocol": PROTOCOL,
        "bundle_digest": bundle["bundle_digest"],
        "status": status,
        "items": items,
        "execution_requirement_status": mode_status,
        "execution_requirement": mode_scopes[0]["execution"] if mode_status == "unique" else None,
        "execution_provenance": mode_scopes,
        "selection_is_authorization": False,
        "postprocessing_repair": False,
    }
    return {**value, "catalog_digest": humans.digest(value)}


def source_selection_schema(bundle):
    catalog = source_catalog(bundle)
    if catalog["status"] in {"malformed", "ambiguous"} or catalog["execution_requirement_status"] in {"malformed", "ambiguous"}:
        raise ClarificationRequired("Complete unambiguous original selector declaration required")
    fields = {v["field"]: v for v in catalog["items"]}
    props = {
        "protocol": {"const": SOURCE_SELECTION_PROTOCOL},
        "bundle_digest": {"const": bundle["bundle_digest"]},
        "catalog_digest": {"const": catalog["catalog_digest"]},
    }
    for field in FIELDS:
        props[field + "_ref"] = {"const": fields[field]["field_ref"] if field in fields else None}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def resolve_sources(bundle, selection):
    schema = source_selection_schema(bundle)
    if (
        type(selection) is not dict
        or set(selection) != set(schema["properties"])
        or any(not _same(selection[key], value["const"]) for key, value in schema["properties"].items())
    ):
        raise SelectorError("Current original selector references required")
    catalog = source_catalog(bundle)
    fields = {v["field"]: v["value"] for v in catalog["items"]}
    value = {
        "protocol": SOURCE_SELECTION_PROTOCOL,
        "bundle_digest": bundle["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "values": fields,
        "provenance": deepcopy(catalog["items"]),
        "selection_is_authorization": False,
        "postprocessing_repair": False,
    }
    return {**value, "resolved_digest": humans.digest(value)}


def contract_digest():
    return humans.digest(
        {
            "protocol": PROTOCOL,
            "fields": list(FIELDS),
            "lexical_contract": lexical.contract_digest(),
            "selector_aware_roles_contract": roles.contract_digest(),
            "human_sources_contract": humans.contract_digest(),
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "selection": "exact original typed conjunction; one actual current descriptor; never cross-profile or default repair",
        }
    )


def execution_scope(message):
    """Use the new finite mode grammar, excluding only exact selector statements.

    No masking, text edits, coordinate rebasing or assistant authorization. Data
    remains original. This provider never imports this module, so no cycle.
    """
    declaration = selector_declarations(message)
    excluded = [(v["declaration_span"]["start"], v["declaration_span"]["end"]) for v in declaration["items"]]
    return roles.execution_scope(message, excluded_ranges=excluded)


def _sha(value):
    return type(value) is str and re.fullmatch("[a-f0-9]{64}", value) is not None


def _descriptor(value):
    common = {"selection", "model_alias", "harness", "profile_kind"}
    if type(value) is not dict or not common <= set(value) or set(value) - common - {"profile_id"}:
        raise SelectorError("Exact current selector descriptor required")
    kind = value["profile_kind"]
    if type(kind) is not str or kind not in {"chat", "keep", "standalone", "rag"}:
        raise SelectorError("Supported current descriptor kind required")
    _typed("model_alias", value["model_alias"])
    _typed("harness", value["harness"])
    if kind in {"standalone", "rag"}:
        if type(value.get("profile_id")) is not str or not 1 <= len(value["profile_id"]) <= 128:
            raise SelectorError("Actual template identity required")
    elif "profile_id" in value:
        raise SelectorError("Read alias/keep cannot impersonate a verified template")
    selection = value["selection"]
    if type(selection) is not str or not 1 <= len(selection) <= 256:
        raise SelectorError("Actual current execution selection required")
    if (
        (kind == "chat" and selection != "chat.default")
        or (kind == "keep" and selection != "keep_current")
        or (kind == "standalone" and selection != "standalone.local_generation")
        or (
            kind == "rag"
            and selection
            not in {
                "rag.keyword",
                "rag.neural_generation.legacy",
                "rag.neural_generation.structured_v2",
                "rag.neural_generation.structured_v3",
                "rag.neural_generation.structured_14b_v4",
            }
        )
    ):
        raise SelectorError("Current descriptor family/selector pair invalid")
    return deepcopy(value)


def choices_catalog(bundle, source_selection, descriptors, observations_digest, baseline_descriptor):
    """Bind server-owned CURRENT verified-table projections, not native values.

    Caller derives descriptors from actual sealed observations/compatibility and
    original execution/rag-generation guards, then reauthorizes before use. The
    digest is integrity, never permission. No profile is invented here. Baseline
    must be the actual read full4/null; record and discovery order is independently
    guarded by the real Broker/compiler, not inferred from this supplied digest.
    """
    resolved = resolve_sources(bundle, source_selection)
    if not _sha(observations_digest) or type(descriptors) is not list or len(descriptors) > 16:
        raise SelectorError("Bounded actual current descriptor set required")
    baseline = baseline_descriptor
    if baseline is not None:
        if type(baseline) is not dict or set(baseline) != {"system_prompt", "model_alias", "harness", "config"}:
            raise SelectorError("Actual complete read baseline required")
        _typed("model_alias", baseline["model_alias"])
        _typed("harness", baseline["harness"])
        if type(baseline["system_prompt"]) is not str or type(baseline["config"]) is not dict:
            raise SelectorError("Typed actual read baseline required")
    if humans.digest(baseline) != bundle["scope"]["baseline_digest"]:
        raise SelectorError("Actual baseline differs from owned human source")
    items = []
    for raw in descriptors:
        desc = _descriptor(raw)
        if desc["profile_kind"] == "keep":
            if baseline is None or not all(_same(desc[f], baseline[f]) for f in FIELDS):
                raise SelectorError("Keep descriptor differs from actual baseline")
        if desc["profile_kind"] == "chat":
            expected_harness = baseline["harness"] if baseline is not None else None
            if desc["model_alias"] != "default-chat" or not _same(desc["harness"], expected_harness):
                raise SelectorError("Chat descriptor is not the actual read-compatible choice")
        item = {
            **desc,
            "bundle_digest": bundle["bundle_digest"],
            "source_selection_digest": resolved["resolved_digest"],
            "observations_digest": observations_digest,
            "baseline_digest": bundle["scope"]["baseline_digest"],
        }
        items.append({**item, "choice_ref": humans.digest(item)[:16]})
    if len({v["selection"] for v in items}) != len(items) or len({v["choice_ref"] for v in items}) != len(items):
        raise SelectorError("Actual current choices are not unique")
    value = {
        "protocol": CATALOG_PROTOCOL,
        "bundle_digest": bundle["bundle_digest"],
        "source_selection": deepcopy(source_selection),
        "source_selection_digest": resolved["resolved_digest"],
        "observations_digest": observations_digest,
        "baseline_descriptor": deepcopy(baseline),
        "items": items,
        "selection_is_authorization": False,
        "no_default_selection": True,
    }
    return {**value, "catalog_digest": humans.digest(value)}


def _catalog(bundle, selection, catalog):
    keys = {
        "protocol",
        "bundle_digest",
        "source_selection",
        "source_selection_digest",
        "observations_digest",
        "baseline_descriptor",
        "items",
        "selection_is_authorization",
        "no_default_selection",
        "catalog_digest",
    }
    if type(catalog) is not dict or set(catalog) != keys or catalog["protocol"] != CATALOG_PROTOCOL:
        raise SelectorError("Current verified selector catalogue required")
    descriptors = [
        {k: v for k, v in item.items() if k in {"selection", "model_alias", "harness", "profile_kind", "profile_id"}}
        for item in catalog["items"]
    ]
    rebuilt = choices_catalog(bundle, selection, descriptors, catalog["observations_digest"], catalog["baseline_descriptor"])
    if not _same(rebuilt, catalog):
        raise SelectorError("Selector catalogue changed; never trust a supplied ref/hash alone")
    return rebuilt


def matching_choices(bundle, source_selection, catalog):
    current = _catalog(bundle, source_selection, catalog)
    resolved = resolve_sources(bundle, source_selection)
    source = source_catalog(bundle)
    wanted, mode = resolved["values"], source["execution_requirement"]
    baseline = current["baseline_descriptor"] or {"model_alias": "default-chat", "harness": None, "config": {}}
    baseline_kind = "rag" if "synthetic_rag" in baseline["config"] else "standalone" if "local_generation" in baseline["config"] else "chat"
    matches = []
    if wanted:
        for item in current["items"]:
            if any(not _same(item[field], value) for field, value in wanted.items()):
                continue
            kind = item["profile_kind"]
            if mode == "keep" and kind != "keep":
                continue
            if mode in {"chat", "standalone", "rag"} and kind != mode:
                continue
            # A harness request cannot silently choose a different model.
            if "model_alias" not in wanted and mode not in {"standalone", "rag"}:
                if not _same(item["model_alias"], baseline["model_alias"]):
                    continue
                if kind in {"standalone", "rag"} and kind != baseline_kind:
                    continue
            # Alias alone cannot add knowledge/retrieval. Original RAG baseline
            # may be preserved via keep; a new RAG template needs a real RAG mode.
            if kind == "rag" and mode != "rag":
                continue
            matches.append(deepcopy(item))
    status = "not_requested" if not wanted else "selectable" if matches else "unsupported"
    value = {
        "protocol": CHOICE_SELECTION_PROTOCOL,
        "status": status,
        "bundle_digest": bundle["bundle_digest"],
        "source_selection_digest": resolved["resolved_digest"],
        "catalog_digest": current["catalog_digest"],
        "items": matches,
        "reason_code": "MODEL_SELECTOR_COMBINATION_UNSUPPORTED" if status == "unsupported" else None,
        "no_default_selection": True,
        "selection_is_authorization": False,
        "postprocessing_repair": False,
    }
    return {**value, "matches_digest": humans.digest(value)}


def selection_schema(bundle, source_selection, catalog):
    matches = matching_choices(bundle, source_selection, catalog)
    if matches["status"] != "selectable":
        raise UnsupportedSelection("No current compatible descriptor; never default/repair")
    return {"type": "string", "enum": [v["choice_ref"] for v in matches["items"]]}


def lower_selection(bundle, source_selection, catalog, selector_choice_ref):
    """Return the ORIGINAL actual execution selection, never a patched draft.

    Native must explicitly select even a singleton reference. A profile is applied
    atomically by the existing platform compiler; this function writes no alias or
    harness. Caller checks fresh catalog/ACL again at actual proposal/human save.
    """
    matches = matching_choices(bundle, source_selection, catalog)
    if type(selector_choice_ref) is not str or not re.fullmatch("[a-f0-9]{16}", selector_choice_ref):
        raise SelectorError("Explicit current selector reference required")
    rows = [v for v in matches["items"] if v["choice_ref"] == selector_choice_ref]
    if matches["status"] != "selectable" or len(rows) != 1:
        raise UnsupportedSelection("Selected combination is not currently available")
    resolved = resolve_sources(bundle, source_selection)
    value = {
        "protocol": "builder-bound-model-selector-lowering-v1",
        "bundle_digest": bundle["bundle_digest"],
        "source_selection": deepcopy(source_selection),
        "source_constraints": resolved["values"],
        "source_provenance": resolved["provenance"],
        "catalog_digest": catalog["catalog_digest"],
        "observations_digest": catalog["observations_digest"],
        "selector_choice_ref": selector_choice_ref,
        "execution_selection": rows[0]["selection"],
        "descriptor": deepcopy(rows[0]),
        "postprocessing_repair": False,
        "executes_actions": False,
        "selection_is_authorization": False,
    }
    return {**value, "lowering_digest": humans.digest(value)}
