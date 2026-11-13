"""Finite human-only tool field refs, separate from actual tool access refs.

Fresh owned bundle verification belongs to the caller. Resolving a declaration
does not discover/authorize tools or make an incompatible profile executable.
"""

from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator

from ai_contract import builder_configuration_roles_v2 as declarations
from ai_contract import builder_human_sources_v1 as sources
from runtime.execution import builder_multiturn_sources_v2 as fields
from runtime.execution import builder_tool_intent_v1 as tools

PROTOCOL = "builder-multiturn-human-tool-field-v2"


def tool_field_catalog(bundle):
    human = sources.source_catalog(bundle)
    items, blocked = [], []
    declaration_contract = declarations.contract_digest()
    for source in human["items"]:
        declaration = declarations.tool_declaration(source["message"])
        if (
            declaration.get("protocol") != declarations.PROTOCOL
            or declaration.get("source_digest") != hashlib.sha256(source["message"].encode()).hexdigest()
            or declaration.get("selection_is_authorization") is not False
        ):
            raise sources.SourceError("Tool declaration source binding differs")
        status = declaration.get("status")
        if status not in {"absent", "unique", "ambiguous", "malformed"}:
            raise sources.SourceError("Unknown tool declaration status")
        if status in {"ambiguous", "malformed"}:
            blocked.append({"source_ref": source["source_ref"], "turn_id": source["turn_id"], "status": status})
            continue
        parsed = declaration["items"]
        if status == "absent":
            if parsed:
                raise sources.SourceError("Absent tool declaration has data")
            continue
        if type(parsed) is not list or len(parsed) != 1:
            raise sources.SourceError("Unique declaration required")
        span = parsed[0]["span"]
        if (
            type(span) is not dict
            or set(span) != {"start", "end", "text"}
            or type(span["start"]) is not int
            or type(span["end"]) is not int
            or not 0 <= span["start"] < span["end"] <= len(source["message"])
            or span["text"] != source["message"][span["start"] : span["end"]]
        ):
            raise sources.SourceError("Tool declaration original span differs")
        # Same typed Request contract consumed later by the actual tool compiler.
        request = tools.REQUEST.validate_python(parsed[0]["request"]).model_dump(mode="json")
        if sources.canonical(request) != sources.canonical(parsed[0]["request"]):
            raise sources.SourceError("Tool request changed during validation")
        item = {
            "bundle_digest": human["bundle_digest"],
            "source_ref": source["source_ref"],
            "turn_id": source["turn_id"],
            "turn_input_digest": source["turn_input_digest"],
            "declaration_contract_digest": declaration_contract,
            "source_digest": declaration["source_digest"],
            "request": request,
            "span": deepcopy(span),
            "span_sha256": hashlib.sha256(span["text"].encode()).hexdigest(),
        }
        items.append({**item, "field_ref": sources.digest(item)[:16]})
    if len({item["field_ref"] for item in items}) != len(items):
        raise sources.SourceError("Short tool field reference collision")
    status = (
        "malformed"
        if any(x["status"] == "malformed" for x in blocked)
        else "ambiguous"
        if blocked or len(items) > 1
        else "unique"
        if items
        else "absent"
    )
    body = {
        "protocol": PROTOCOL,
        "bundle_digest": human["bundle_digest"],
        "declaration_contract_digest": declaration_contract,
        "status": status,
        "items": items,
        "blocked_sources": blocked,
        "selection_is_authorization": False,
    }
    return {**body, "catalog_digest": sources.digest(body)}


def selection_schema(bundle):
    catalog = tool_field_catalog(bundle)
    if catalog["status"] in {"ambiguous", "malformed"}:
        raise fields.ClarificationRequired("Tool declaration needs an explicit human clarification")
    return {
        "type": "object",
        "properties": {
            "protocol": {"const": PROTOCOL, "type": "string"},
            "bundle_digest": {"const": catalog["bundle_digest"], "type": "string"},
            "catalog_digest": {"const": catalog["catalog_digest"], "type": "string"},
            "tools_ref": {"enum": [catalog["items"][0]["field_ref"]] if catalog["status"] == "unique" else [None]},
        },
        "required": ["protocol", "bundle_digest", "catalog_digest", "tools_ref"],
        "additionalProperties": False,
    }


def resolve_tool_field(bundle, selection):
    if not Draft202012Validator(selection_schema(bundle)).is_valid(selection):
        raise sources.SourceError("Tool field is not a current exact human reference")
    catalog = tool_field_catalog(bundle)
    explicit = catalog["status"] == "unique"
    item = catalog["items"][0] if explicit else None
    body = {
        "protocol": "builder-resolved-human-tool-field-v1",
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "explicit": explicit,
        "request": deepcopy(item["request"]) if explicit else {"mode": "keep"},
        "provenance": deepcopy(item),
        "selection_is_authorization": False,
        "postprocessing_repair": False,
        "executes_actions": False,
    }
    return {**body, "resolved_digest": sources.digest(body)}


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "human_sources_contract": sources.contract_digest(),
            "declaration_contract": declarations.contract_digest(),
            "typed_tool_contract": tools.contract_digest(),
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
    )
