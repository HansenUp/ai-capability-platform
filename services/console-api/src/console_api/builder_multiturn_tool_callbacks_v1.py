"""V22 signed read-only callbacks; independent shared-source validation.

No Runtime import in Console production. Runtime compiler is used only by tests
as an independent producer. Parent route/admission/actual Broker retain control.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from copy import deepcopy

from fastapi import HTTPException
from jsonschema import Draft202012Validator

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_tool_declarations_v1 as declarations
from ai_contract import builder_tool_declarations_v1 as roles
from ai_contract.builder_context_transport import ContextProofUnavailable
from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from console_api import builder_capabilities as catalogs
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_client as client
from console_api import builder_planning_context as context
from console_api import db
from console_api.auth import Role
from console_api.builder_contracts import payload_digest
from console_api.capability_catalog import _identity, _token

PROFILE = "managed-builder-v22"
POLICY = "builder-managed-staged-decision-v6"
NATIVE_PROTOCOL = "builder-staged-native-functions-v6"
CALLBACK_PROTOCOL = "builder-staged-callback-v1"
HUMAN_PROTOCOL = "builder-multiturn-human-field-selection-v1"
TOOL_PROTOCOL = "builder-multiturn-human-tool-field-v1"
FIELDS = ("persona", "execution", "config")


class _ClarificationRequired(sources.SourceError):
    pass


def invalid():
    raise HTTPException(409, "Managed multi-turn source changed or is unavailable")


def _tool_request(value):
    if type(value) is not dict or value.get("mode") not in {"keep", "none", "inherit", "selected"}:
        raise sources.SourceError("Invalid tool declaration")
    if value["mode"] != "selected":
        if set(value) != {"mode"}:
            raise sources.SourceError("Unexpected tool declaration keys")
    else:
        names = value.get("names")
        if (
            set(value) != {"mode", "names"}
            or type(names) is not list
            or not 1 <= len(names) <= 2
            or any(type(name) is not str or not name.strip() or len(name) > 128 for name in names)
            or len(set(names)) != len(names)
        ):
            raise sources.SourceError("Invalid original tool names")
    sources.canonical(value)
    return deepcopy(value)


def _bind_plan_input(bundle, plan_input):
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


def _human_catalog(bundle):
    catalog = sources.source_catalog(bundle)
    fields = {key: {"status": "absent", "items": []} for key in FIELDS}
    for source in catalog["items"]:
        scope = roles.intent_scopes(source["message"])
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


def _human_schema(bundle):
    if any(roles.execution_parameter_scope(item["message"])["status"] != "absent" for item in sources.source_catalog(bundle)["items"]):
        raise _ClarificationRequired("EXPLICIT_EXECUTION_PARAMETERS_REQUIRE_SELECTION")
    catalog = _human_catalog(bundle)
    if any(v["status"] in {"ambiguous", "malformed"} for v in catalog["fields"].values()):
        raise _ClarificationRequired("Multiple or malformed human declarations; never choose first/last")
    properties = {
        "protocol": {"const": HUMAN_PROTOCOL, "type": "string"},
        "bundle_digest": {"const": catalog["bundle_digest"], "type": "string"},
        "catalog_digest": {"const": catalog["catalog_digest"], "type": "string"},
    }
    for field, value in catalog["fields"].items():
        properties[field + "_ref"] = {"enum": [value["items"][0]["field_ref"]] if value["status"] == "unique" else [None]}
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _resolve_human(bundle, selection):
    """Resolve exact original spans. Never use assistant content or repair a ref."""
    from jsonschema import Draft202012Validator

    schema = _human_schema(bundle)
    if not Draft202012Validator(schema).is_valid(selection):
        raise sources.SourceError("Human field selection differs from current source")
    catalog = _human_catalog(bundle)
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
        "protocol": "builder-multiturn-resolved-human-fields-v1",
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "fields": result,
        "provenance": provenance,
        "postprocessing_repair": False,
        "executes_actions": False,
        "selection_is_authorization": False,
    }
    return {**body, "resolved_digest": sources.digest(body)}


def _tool_catalog(bundle):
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
        request = _tool_request(parsed[0]["request"])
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
        "protocol": TOOL_PROTOCOL,
        "bundle_digest": human["bundle_digest"],
        "declaration_contract_digest": declaration_contract,
        "status": status,
        "items": items,
        "blocked_sources": blocked,
        "selection_is_authorization": False,
    }
    return {**body, "catalog_digest": sources.digest(body)}


def _tool_schema(bundle):
    catalog = _tool_catalog(bundle)
    if catalog["status"] in {"ambiguous", "malformed"}:
        raise _ClarificationRequired("Tool declaration needs an explicit human clarification")
    return {
        "type": "object",
        "properties": {
            "protocol": {"const": TOOL_PROTOCOL, "type": "string"},
            "bundle_digest": {"const": catalog["bundle_digest"], "type": "string"},
            "catalog_digest": {"const": catalog["catalog_digest"], "type": "string"},
            "tools_ref": {"enum": [catalog["items"][0]["field_ref"]] if catalog["status"] == "unique" else [None]},
        },
        "required": ["protocol", "bundle_digest", "catalog_digest", "tools_ref"],
        "additionalProperties": False,
    }


def _resolve_tools(bundle, selection):
    if not Draft202012Validator(_tool_schema(bundle)).is_valid(selection):
        raise sources.SourceError("Tool field is not a current exact human reference")
    catalog = _tool_catalog(bundle)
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


def reconstruct_record(bundle, arguments, plan_input):
    """Independent exact source record, not a Runtime compiler import."""
    if type(arguments) is not dict or set(arguments) != {"human_selection", "tools_source_selection", "execution", "rag_generation"}:
        raise sources.SourceError("Record arguments invalid")
    human = _resolve_human(bundle, arguments["human_selection"])
    tool = _resolve_tools(bundle, arguments["tools_source_selection"])
    execution, generation = arguments["execution"], arguments["rag_generation"]
    if type(execution) is not str or execution not in {"keep", "chat", "standalone", "rag"}:
        raise sources.SourceError("Execution declaration invalid")
    if (
        (execution == "rag") != (generation is not None)
        or generation is not None
        and (type(generation) is not str or generation not in {"keyword", "legacy", "structured_v2", "structured_v3", "structured_14b_v4"})
    ):
        raise sources.SourceError("Execution generation pair invalid")
    if human["fields"]["execution"] is not None and human["fields"]["execution"] != execution:
        raise sources.SourceError("Execution contradicts human source")
    if execution == "keep" and plan_input.get("baseline") is None:
        raise sources.SourceError("No baseline execution to keep")
    base = {
        "protocol": "builder-human-tools-composer-v1",
        "binding": _bind_plan_input(bundle, plan_input),
        "human_selection": deepcopy(arguments["human_selection"]),
        "tools_source_selection": deepcopy(arguments["tools_source_selection"]),
        "human_fields": human,
        "tool_field": tool,
        "postprocessing_repair": False,
        "executes_actions": False,
        "selection_is_authorization": False,
    }
    record = {**base, "requirements_digest": sources.digest(base)}
    value = {"protocol": NATIVE_PROTOCOL, "record": record, "execution": execution, "rag_generation": generation}
    return {**value, "requirements_digest": sources.digest(value)}


async def _fresh(sid, tid, body, op):
    async with db.SessionLocal() as session:
        bundle = await reader.read_source_bundle(session, sid, tid, op)
        row = await session.get(db.BuilderConversationTurn, tid, populate_existing=True)
        if row is None or type(row.input) is not dict:
            invalid()
        binding = row.input.get("managed_run")
        plan_input = row.input.get("planner_input")
        if type(binding) is not dict or type(plan_input) is not dict:
            invalid()
        if (
            binding.get("run_id") != body.run_id
            or binding.get("definition_digest") != body.definition_digest
            or type(binding.get("session_revision")) is not int
            or binding["session_revision"] != bundle["scope"]["session_revision"]
            or binding.get("source_bundle_digest") != bundle["bundle_digest"]
            or binding.get("planner_input_digest") != payload_digest(plan_input)
            or binding.get("baseline_digest") != payload_digest(row.input["baseline"])
        ):
            invalid()
        if client.bound_profile(binding) != (PROFILE, POLICY) or client.bound_resource(binding) is None:
            invalid()
        native = client.bound_native(binding)
        if native is None or native.get("native_protocol") != NATIVE_PROTOCOL:
            invalid()
        _bind_plan_input(bundle, plan_input)
        return {"bundle": bundle, "planner_input": deepcopy(plan_input), "binding": deepcopy(binding)}


def _record_envelope(body, initial, *, discovery=False):
    envelope = body.compilation_evidence
    expected_keys = {"protocol", "record_arguments", "record_result"} if discovery else {"protocol", "record_result"}
    if type(envelope) is not dict or set(envelope) != expected_keys or envelope["protocol"] != CALLBACK_PROTOCOL:
        invalid()
    args = envelope["record_arguments"] if discovery else body.tool_call["arguments"]
    result = reconstruct_record(initial["bundle"], args, initial["planner_input"])
    if sources.canonical(result) != sources.canonical(envelope["record_result"]):
        invalid()
    return result


async def execute_callback(sid, tid, body, request, op):
    """Parent routes only explicit v22 here; this function also verifies HMAC.

    No DB write/CAS occurs in a read-only callback. Fresh state is checked before
    and after every external operation; parent final proposal/save CAS and the
    Runtime actual ordered RunEvent proof remain mandatory independent gates.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    call = body.tool_call
    if (
        type(call) is not dict
        or set(call) != {"name", "arguments"}
        or type(call["name"]) is not str
        or type(call["arguments"]) is not dict
        or call["name"] not in {"record_requirements", "discover_tools"}
        or body.candidate is not None
        or body.candidate_rejection is not None
    ):
        invalid()
    if len(sources.canonical(body.model_dump(mode="json")).encode()) > sources.MAX_BYTES:
        raise HTTPException(422, "Managed callback exceeds source budget")
    token = _token(request)
    try:
        async with asyncio.timeout(35):
            async with asyncio.timeout(5):
                await _identity(token, op)
            packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            async with asyncio.timeout(5):
                initial = await _fresh(sid, tid, body, op)
            if call["name"] == "record_requirements":
                result = _record_envelope(body, initial)
            else:
                recorded = _record_envelope(body, initial, discovery=True)
                original = recorded["record"]["tool_field"]["request"]
                if original["mode"] != "selected" or call["arguments"] != {"query": " ".join(original["names"])}:
                    invalid()
                query = call["arguments"]["query"]
                if type(query) is not str or not 1 <= len(query) <= 1000:
                    invalid()
                result = await catalogs.tools(sid, context.scoped_request(request, {"query": query, "limit": 5}), query, 5, op)
                scope = initial["bundle"]["scope"]
                expected = {
                    "protocol": "builder-session-capabilities-v1",
                    "session_id": sid,
                    "tenant_id": op.tenant,
                    "user_id": op.user,
                    "agent_id": scope["agent_id"],
                    "version": scope["version"],
                    "category": "tools",
                }
                if (
                    type(result) is not dict
                    or any(result.get(key) != value for key, value in expected.items())
                    or result.get("selection_is_authorization") is not False
                ):
                    invalid()
                catalog = result.get("catalog")
                if (
                    type(catalog) is not dict
                    or catalog.get("tenant_id") != op.tenant
                    or catalog.get("subject") != "human:" + op.user
                    or catalog.get("agent_id") != scope["agent_id"]
                    or catalog.get("version") != scope["version"]
                    or catalog.get("config_digest") != scope["baseline_digest"]
                    or catalog.get("source") != "gateway_policy_search"
                ):
                    invalid()
            async with asyncio.timeout(5):
                await _identity(token, op)
            async with asyncio.timeout(5):
                current = await _fresh(sid, tid, body, op)
            if sources.canonical(initial) != sources.canonical(current):
                invalid()
            response = {
                "protocol": "managed-builder-tool-observation-v1",
                "session_id": sid,
                "turn_id": tid,
                "run_id": body.run_id,
                "tenant_id": op.tenant,
                "subject": "human:" + op.user,
                "definition_digest": body.definition_digest,
                "tool_name": call["name"],
                "result": result,
                "result_digest": payload_digest(result),
            }
            sources.canonical(response)
            return response
    except TimeoutError as exc:
        raise HTTPException(503, "Managed callback deadline exceeded; inspect original Run") from exc
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise HTTPException(409, "Managed multi-turn source invalid or changed") from exc
