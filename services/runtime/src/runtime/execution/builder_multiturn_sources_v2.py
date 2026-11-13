"""Human-only multi-turn field references for a future explicit Builder version.

No database, model, transport or authorization. Parent must verify fresh owned
source bundle; actual resource discovery and final human/CAS remain independent.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_configuration_roles_v2 as roles
from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_model_selector_sources_v1 as selectors

PROTOCOL = "builder-multiturn-human-field-selection-v2"
FIELDS = ("persona", "execution", "config")


class ClarificationRequired(sources.SourceError):
    code = "BUILDER_HUMAN_SOURCE_CLARIFICATION_REQUIRED"


def bind_plan_input(bundle, plan_input):
    """Match actual planner message/baseline; bundle is separately fresh-verified.

    History display is not reparsed as source. Full original Turn history stays
    in the bundle, independently of legacy PlanInput.history's display limit.
    """
    source = sources.source_catalog(bundle)
    current = next(row for row in bundle["turns"] if row["turn_id"] == bundle["current_turn_id"])
    value = plan_input.model_dump(mode="json") if hasattr(plan_input, "model_dump") else plan_input
    if (
        type(value) is not dict
        or value.get("message") != current["message"]
        or sources.digest(value.get("baseline")) != bundle["scope"]["baseline_digest"]
    ):
        raise sources.SourceError("Actual PlanInput source differs")
    return {
        "protocol": "builder-human-source-plan-binding-v1",
        "bundle_digest": source["bundle_digest"],
        "plan_input_digest": sources.digest(value),
        "baseline_digest": bundle["scope"]["baseline_digest"],
        "current_turn_id": current["turn_id"],
        "agent_revision": bundle["scope"]["agent_revision"],
    }


def field_catalog(bundle):
    catalog = sources.source_catalog(bundle)
    fields = {key: {"status": "absent", "items": []} for key in FIELDS}
    for source in catalog["items"]:
        scope = roles.intent_scopes(source["message"])
        declaration = selectors.selector_declarations(source["message"])
        excluded = [(item["declaration_span"]["start"], item["declaration_span"]["end"]) for item in declaration["items"]]
        scope["execution_scope"] = roles.execution_scope(source["message"], excluded_ranges=excluded)
        for field in FIELDS:
            value = scope[field + "_scope"]
            if value["status"] in {"ambiguous", "malformed"}:
                fields[field]["status"] = value["status"]
                continue
            if value["status"] != "unique":
                continue
            if field == "persona":
                payload = {"span": value["ranges"][0]}
            elif field == "config":
                payload = {"assignment": value["assignment"]}
            else:
                payload = {"execution": value["execution"], "ranges": value["source_ranges"]}
            item = {
                "field": field,
                "source_ref": source["source_ref"],
                "turn_id": source["turn_id"],
                "bundle_digest": catalog["bundle_digest"],
                "source_scope_digest": scope["scope_digest"],
                **payload,
            }
            fields[field]["items"].append({**item, "field_ref": sources.digest(item)[:16]})
    for value in fields.values():
        if value["status"] in {"ambiguous", "malformed"}:
            continue
        value["status"] = "absent" if not value["items"] else "unique" if len(value["items"]) == 1 else "ambiguous"
    refs = [item["field_ref"] for value in fields.values() for item in value["items"]]
    if len(refs) != len(set(refs)):
        raise sources.SourceError("Field reference collision")
    body = {
        "protocol": "builder-multiturn-human-field-catalog-v1",
        "bundle_digest": catalog["bundle_digest"],
        "fields": fields,
        "selection_is_authorization": False,
        "postprocessing_repair": False,
    }
    return {**body, "catalog_digest": sources.digest(body)}


def selection_schema(bundle):
    # Independent selectors are selected and validated separately by v8.
    catalog = field_catalog(bundle)
    if any(v["status"] in {"ambiguous", "malformed"} for v in catalog["fields"].values()):
        raise ClarificationRequired("Multiple or malformed human declarations; never choose first/last")
    properties = {
        "protocol": {"const": PROTOCOL, "type": "string"},
        "bundle_digest": {"const": catalog["bundle_digest"], "type": "string"},
        "catalog_digest": {"const": catalog["catalog_digest"], "type": "string"},
    }
    for field, value in catalog["fields"].items():
        properties[field + "_ref"] = {"enum": [value["items"][0]["field_ref"]] if value["status"] == "unique" else [None]}
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def resolve_selection(bundle, selection):
    """Resolve exact original spans. Never use assistant content or repair a ref."""
    from jsonschema import Draft202012Validator

    schema = selection_schema(bundle)
    if not Draft202012Validator(schema).is_valid(selection):
        raise sources.SourceError("Human field selection differs from current source")
    catalog = field_catalog(bundle)
    result = {"persona": None, "execution": None, "config_merge": None}
    provenance = {}
    for field, value in catalog["fields"].items():
        if value["status"] != "unique":
            continue
        item = value["items"][0]
        provenance[field] = deepcopy(item)
        if field == "persona":
            result["persona"] = item["span"]["text"]
        elif field == "execution":
            result["execution"] = item["execution"]
        else:
            assignment = item["assignment"]
            parsed = json.loads(assignment["text"])
            for part in reversed(assignment["path"]):
                parsed = {part: parsed}
            result["config_merge"] = parsed
    body = {
        "protocol": "builder-multiturn-resolved-human-fields-v2",
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "fields": result,
        "provenance": provenance,
        "postprocessing_repair": False,
        "executes_actions": False,
        "selection_is_authorization": False,
    }
    return {**body, "resolved_digest": sources.digest(body)}


def clarification_basis(bundle):
    """Fixed diagnosis only; a model must still ask a real, specific question."""
    catalog = field_catalog(bundle)
    blocked = {key: value["status"] for key, value in catalog["fields"].items() if value["status"] in {"ambiguous", "malformed"}}
    parameter_status = selectors.source_catalog(bundle)["status"]
    parameters = parameter_status in {"malformed", "ambiguous"}
    if parameters:
        blocked["execution_parameters"] = parameter_status
    return {
        "protocol": "builder-human-clarification-basis-v1",
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "blocked_fields": blocked,
        "record_allowed": not blocked,
        "reason_code": ("EXPLICIT_EXECUTION_PARAMETERS_AMBIGUOUS" if parameters else "HUMAN_SOURCE_AMBIGUOUS" if blocked else None),
        "authorizes_actions": False,
    }


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "human_source_contract": sources.contract_digest(),
            "role_contract": roles.contract_digest(),
            "selector_contract": selectors.contract_digest(),
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
    )
