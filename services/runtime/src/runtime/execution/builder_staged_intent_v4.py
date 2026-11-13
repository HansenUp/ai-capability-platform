"""Pure staged requirements -> observed reference -> platform candidate compiler.

Not a planner policy, HTTP dispatcher, authorization cache or second workflow.
The managed Runner must supply only current human-bound ToolBroker observations.
Original input and opaque values are never replaced by a model reconstruction.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_contract import builder_configuration_roles_v1 as source_roles
from ai_contract.builder_literal_roles_v1 import CONTRACT as PERSONA_SCOPE_CONTRACT
from ai_contract.builder_literal_roles_v1 import contract_digest as persona_source_contract_digest
from ai_contract.builder_literal_roles_v1 import persona_scope as explicit_persona_source_scope
from runtime.execution import builder_planner as planner
from runtime.execution import builder_tool_decision_v18 as compiler

VERSION = "builder-staged-intent-v4"
QUALIFICATION = "NOT_QUALIFIED"


class StageError(ValueError):
    code = "BUILDER_STAGED_INTENT_INVALID"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class MessageSpan(Strict):
    """Unicode code-point offsets into original message, end exclusive."""

    start: int = Field(ge=0, le=2000)
    end: int = Field(ge=1, le=2000)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class AssignmentSpan(MessageSpan):
    path_span: MessageSpan
    path: list[str]


class Requirements(Strict):
    protocol: Literal["builder-staged-requirements-v1"]
    input_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    execution: Literal["keep", "chat", "standalone", "rag"]
    rag_generation: Literal["keyword", "legacy", "structured_v2", "structured_v3", "structured_14b_v4"] | None
    persona_span: MessageSpan | None
    config_merge_span: MessageSpan | AssignmentSpan | None


class ReferenceSelection(Strict):
    protocol: Literal["builder-staged-selection-v1"]
    requirements_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    catalog_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    reference: str = Field(pattern=r"^[a-f0-9]{64}$")


def original(value):
    return planner.PlanInput.model_validate(value).model_dump(mode="json")


def text_for(span, message):
    if span is None:
        return None
    if not 0 <= span.start < span.end <= len(message):
        raise StageError("Original message range invalid")
    text = message[span.start : span.end]
    if hashlib.sha256(text.encode()).hexdigest() != span.sha256:
        raise StageError("Original message range digest changed")
    return text


def _object(text):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise StageError("Duplicate original JSON key")
            result[key] = value
        return result

    def constant(_):
        raise StageError("Nonfinite original JSON value")

    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
        if type(value) is not dict:
            raise StageError("Original config merge must be an object")
        planner.builder_patch.safe_json(value)
        return value
    except (ValueError, TypeError, RecursionError) as exc:
        raise StageError("Original JSON config range invalid") from exc


def validate_requirements(value, plan_input):
    body = original(plan_input)
    req = Requirements.model_validate(value)
    scopes = source_intent_scopes(body)
    if not recording_allowed(body):
        raise StageError("Recorded source roles require clarification")
    mode = scopes["execution_scope"]
    if mode["status"] == "unique" and req.execution != mode["execution"]:
        raise StageError("Recorded execution differs from source role")
    persona_role = scopes["persona_scope"]
    if persona_role["status"] == "unique":
        expected_persona = persona_role["ranges"][0]
        span = req.persona_span
        if span is None or any(getattr(span, k) != expected_persona[k] for k in ("start", "end", "sha256")):
            raise StageError("Recorded persona source changed")
    config_role = scopes["config_scope"]
    if req.config_merge_span is not None and not any(
        all(getattr(req.config_merge_span, k) == v[k] for k in ("start", "end", "sha256")) for v in config_role["eligible_object_ranges"]
    ):
        raise StageError("Config reference is not a top-level source JSON object")
    if config_role["status"] == "unique":
        expected = config_role["assignment"]
        span = req.config_merge_span
        if span is None or any(getattr(span, k) != expected[k] for k in ("start", "end", "sha256")):
            raise StageError("Recorded config source changed")
        if expected["path"] and (not isinstance(span, AssignmentSpan) or span.path != expected["path"]):
            raise StageError("Recorded config outer path changed")
        if not expected["path"] and isinstance(span, AssignmentSpan):
            raise StageError("Recorded root config gained a path")
    if req.input_digest != digest(body) or (req.execution == "rag") != (req.rag_generation is not None):
        raise StageError("Requirements differ from original input")
    if req.execution == "keep" and body["baseline"] is None:
        raise StageError("No original execution to preserve")
    persona = text_for(req.persona_span, body["message"])
    if persona is not None and not persona.strip():
        raise StageError("Empty literal persona")
    text = text_for(req.config_merge_span, body["message"])
    config = _object(text) if text is not None else None
    if isinstance(req.config_merge_span, AssignmentSpan):
        import re

        part = req.config_merge_span
        path_text = text_for(part.path_span, body["message"])
        if (part.path_span.start > 0 and re.fullmatch(r"[A-Za-z0-9_.]", body["message"][part.path_span.start - 1])) or not re.fullmatch(
            r"config(?:\.[A-Za-z_][A-Za-z0-9_]*)+", path_text or ""
        ):
            raise StageError("Explicit config assignment path invalid")
        path = path_text.split(".")[1:]
        if canonical(path) != canonical(part.path) or not path or any(v in planner.builder_patch.FORBIDDEN for v in path):
            raise StageError("Explicit config assignment path changed")
        if part.path_span.end > part.start or not re.fullmatch(r"\s*=\s*", body["message"][part.path_span.end : part.start]):
            raise StageError("Explicit config assignment syntax changed")
        for key in reversed(path):
            config = {key: config}
    return req, body, persona, config


def _selection(req):
    return {"keep": "keep_current", "chat": "chat.default", "standalone": "standalone.local_generation"}.get(
        req.execution, "rag.keyword" if req.rag_generation == "keyword" else "rag.neural_generation." + str(req.rag_generation)
    )


def discovery_plan(requirements, plan_input, observations):
    """Derive legal next phase from actual observations, never a mutable ledger."""
    req, body, _, _ = validate_requirements(requirements, plan_input)
    # This validates every actual envelope and preserves exact original baseline.
    compiler.observed_body(body, observations)
    names = [value.tool_name if isinstance(value, compiler.Observation) else value["tool_name"] for value in observations]
    if "read_current_draft" not in names:
        return {"phase": "read_required", "tool": "read_current_draft", "arguments": {}}
    needed = {"standalone": "discover_models", "rag": "discover_rag"}.get(req.execution)
    if needed and needed not in names:
        arguments = (
            {}
            if needed == "discover_models"
            else {"query": body["message"], "generation": "legacy" if req.rag_generation == "keyword" else req.rag_generation}
        )
        return {"phase": "discovery_required", "tool": needed, "arguments": arguments}
    return {"phase": "reference_selection", "tool": None, "arguments": None}


def reference_catalog(requirements, plan_input, observations):
    req, body, _, _ = validate_requirements(requirements, plan_input)
    stage = discovery_plan(requirements, body, observations)
    if stage["phase"] != "reference_selection":
        raise StageError("Real read/discovery must precede reference selection")
    table = compiler.execution_choice_table(body, observations)
    selected = _selection(req)
    entries = []
    for item in table["items"]:
        if item["selection"] != selected:
            continue
        ref = digest(
            {
                "version": VERSION,
                "input_digest": req.input_digest,
                "requirements_digest": digest(req.model_dump(mode="json")),
                "choice_digest": table["choice_digest"],
                "item": item,
            }
        )
        entries.append({"reference": ref, "traits": deepcopy(item["traits"]), "can_apply": item["applicability"].get("can_apply") is True})
    catalog = {
        "protocol": "builder-staged-reference-catalog-v1",
        "input_digest": req.input_digest,
        "requirements_digest": digest(req.model_dump(mode="json")),
        "observations_digest": table["observations_digest"],
        "items": entries,
        "selection_is_authorization": False,
        "status": "selectable" if entries and any(v["can_apply"] for v in entries) else "clarification_required",
        "reason_code": None
        if entries and any(v["can_apply"] for v in entries)
        else "OBSERVED_EXECUTION_INCOMPATIBLE"
        if entries
        else "OBSERVED_EXECUTION_UNAVAILABLE",
    }
    catalog["catalog_digest"] = digest(catalog)
    return catalog


def compile_selection(requirements, selection, plan_input, observations):
    req, body, persona, config = validate_requirements(requirements, plan_input)
    choice = ReferenceSelection.model_validate(selection)
    catalog = reference_catalog(requirements, body, observations)
    if (
        choice.requirements_digest != catalog["requirements_digest"]
        or choice.catalog_digest != catalog["catalog_digest"]
        or catalog["status"] != "selectable"
        or len([v for v in catalog["items"] if v["reference"] == choice.reference and v["can_apply"]]) != 1
    ):
        raise StageError("Selection is not a current applicable observed reference")
    intent = {
        "decision": "propose",
        "execution": {"selection": _selection(req)},
        "persona": {"kind": "keep"} if persona is None else {"kind": "set", "value": persona},
        "harness": {"kind": "keep"},
        "config": {"kind": "keep"} if config is None else {"kind": "merge", "value": config},
        "question": None,
    }
    plan, proof = compiler.compile_observed_intent(intent, body, observations)
    return plan, {
        "protocol": VERSION,
        "input_digest": req.input_digest,
        "requirements_digest": catalog["requirements_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "reference": choice.reference,
        "candidate_digest": proof["candidate_digest"],
        "compiler_evidence": proof,
        "literal_values_origin": "original-message-codepoint-ranges-v1",
        "postprocessing_repair": False,
        "executes_actions": False,
        "confirmable": False,
        "selection_is_authorization": False,
    }


def explicit_persona_ranges(plan_input):
    return explicit_persona_source_scope(original(plan_input)["message"])


def persona_role_scope(plan_input):
    scope = explicit_persona_ranges(plan_input)
    reference = None
    if scope["status"] == "unique":
        start, end = scope["ranges"][0]["start"], scope["ranges"][0]["end"]
        candidates = [v for v in literal_catalog(plan_input) if v["start"] == start and v["end"] == end]
        if len(candidates) != 1 or candidates[0]["kind"] == "config_assignment":
            raise StageError("Explicit persona source reference unavailable")
        reference = candidates[0]["literal_ref"]
    return {
        "contract": PERSONA_SCOPE_CONTRACT,
        "status": scope["status"],
        "persona_ref": reference,
        "source_scope_digest": scope["scope_digest"],
    }


def source_intent_scopes(plan_input):
    return source_roles.intent_scopes(original(plan_input)["message"])


def recording_allowed(plan_input):
    body = original(plan_input)
    scopes = source_intent_scopes(body)
    if any(scopes[k]["status"] in {"malformed", "ambiguous"} for k in ("persona_scope", "execution_scope", "config_scope")):
        return False
    return not (scopes["execution_scope"]["execution"] == "keep" and body["baseline"] is None)


def prompt_source_roles(plan_input):
    scopes = source_intent_scopes(plan_input)
    config = scopes["config_scope"]
    return {
        "protocol": scopes["protocol"],
        "source_digest": scopes["source_digest"],
        "scope_digest": scopes["scope_digest"],
        "execution_scope": {"status": scopes["execution_scope"]["status"], "execution": scopes["execution_scope"]["execution"]},
        "config_scope": {
            "status": config["status"],
            "config_merge_ref": _config_source_ref(plan_input, scopes) if config["status"] == "unique" else None,
            "path": config["assignment"]["path"] if config["assignment"] else None,
        },
    }


def _config_source_ref(plan_input, scopes):
    assignment = scopes["config_scope"]["assignment"]
    if assignment is None:
        return None
    matches = [v for v in literal_catalog(plan_input) if all(v[k] == assignment[k] for k in ("start", "end", "sha256"))]
    if len(matches) != 1:
        raise StageError("Explicit config source reference unavailable")
    return matches[0]["literal_ref"]


def eligible_config_item(item, scopes):
    return any(all(item[k] == v[k] for k in ("start", "end", "sha256")) for v in scopes["config_scope"]["eligible_object_ranges"])


def requirements_schema(plan_input):
    body = original(plan_input)
    items = literal_catalog(body)
    scopes = source_intent_scopes(body)
    role = persona_role_scope(body)
    if not recording_allowed(body):
        raise StageError("Explicit persona requires clarification")
    schema = NativeRequirements.model_json_schema()
    schema["properties"]["persona_ref"] = {"enum": [None, *[v["literal_ref"] for v in items if v["kind"] != "config_assignment"]]}
    if role["status"] == "unique":
        schema["properties"]["persona_ref"] = {"enum": [role["persona_ref"]]}
    schema["properties"]["config_merge_ref"] = {
        "enum": [
            None,
            *[v["literal_ref"] for v in items if v["kind"] in {"json_object", "config_assignment"} and eligible_config_item(v, scopes)],
        ]
    }
    # Complete object branches: the actual C++ converter must constrain the
    # cross-field pair, rather than accepting independent enums then rejecting
    # only at the next ToolBroker step.
    if scopes["config_scope"]["status"] == "unique":
        schema["properties"]["config_merge_ref"] = {"enum": [_config_source_ref(body, scopes)]}
    result = shared_requirement_schema(schema, baseline=body["baseline"] is not None)
    if scopes["execution_scope"]["status"] == "unique":
        mode = scopes["execution_scope"]["execution"]
        result["oneOf"] = [v for v in result["oneOf"] if v["properties"]["execution"]["const"] == mode]
    return result


def hoist_leaf_defs(schema):
    """Collect only schema $defs; no user request/config data enters this function."""
    definitions = {}

    def walk(value):
        if isinstance(value, dict):
            for name, leaf in value.get("$defs", {}).items():
                if name in definitions and definitions[name] != leaf:
                    raise StageError("Conflicting schema leaf definition")
                definitions[name] = deepcopy(leaf)
            return {k: walk(v) for k, v in value.items() if k != "$defs"}
        return [walk(v) for v in value] if isinstance(value, list) else value

    result = walk(schema)
    if definitions:
        result["$defs"] = definitions
    return result


def shared_requirement_schema(schema, *, baseline):
    schema = deepcopy(schema)
    definitions = {}
    for name in ("persona_ref", "config_merge_ref"):
        key = "staged_" + name
        definitions[key] = schema["properties"][name]
        schema["properties"][name] = {"$ref": "#/$defs/" + key}
    return {"oneOf": requirement_branches(schema, baseline=baseline), "$defs": definitions}


def requirement_branches(schema, *, baseline):
    branches = []
    for execution in (["keep"] if baseline else []) + ["chat", "standalone", "rag"]:
        branch = deepcopy(schema)
        branch["properties"]["execution"] = {"type": "string", "const": execution}
        branch["properties"]["rag_generation"] = (
            {"type": "string", "enum": ["keyword", "legacy", "structured_v2", "structured_v3", "structured_14b_v4"]}
            if execution == "rag"
            else {"type": "null"}
        )
        branches.append(branch)
    return branches


def selection_schema(requirements, plan_input, observations):
    catalog = reference_catalog(requirements, plan_input, observations)
    references = [item["reference"] for item in catalog["items"] if item["can_apply"]]
    if not references:
        raise StageError("No applicable reference; clarification required")
    schema = ReferenceSelection.model_json_schema()
    for key in ("requirements_digest", "catalog_digest"):
        schema["properties"][key] = {"const": catalog[key], "type": "string"}
    schema["properties"]["reference"] = {"enum": references, "type": "string"}
    return schema


def contract_digest():
    return digest(
        {
            "version": VERSION,
            "requirements": Requirements.model_json_schema(),
            "selection": ReferenceSelection.model_json_schema(),
            "native_requirements": NativeRequirements.model_json_schema(),
            "literal_catalog_version": "syntax-lines-quotes-balanced-json-explicit-config-path-v2",
            "persona_scope_contract": PERSONA_SCOPE_CONTRACT,
            "persona_source_contract_digest": persona_source_contract_digest(),
            "configuration_source_contract_digest": source_roles.contract_digest(),
            "literal_origin": "original-message-codepoint-ranges-v1",
            "compiler_choice_contract": compiler.choice_contract_digest(),
            "authorization": "current-owned-Runner-ToolBroker; final human save remains independent",
        }
    )


class NativeRequirements(Strict):
    protocol: Literal["builder-staged-native-requirements-v4"]
    execution: Literal["keep", "chat", "standalone", "rag"]
    rag_generation: Literal["keyword", "legacy", "structured_v2", "structured_v3", "structured_14b_v4"] | None
    persona_ref: Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")] | None
    config_merge_ref: Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")] | None

    @model_validator(mode="after")
    def execution_generation_pair(self):
        if (self.execution == "rag") != (self.rag_generation is not None):
            raise ValueError("Execution/generation pair invalid")
        return self


def literal_catalog(plan_input):
    """Syntax-derived possibilities only. Nothing is assigned a persona/config role."""
    import re

    body = original(plan_input)
    message = body["message"]
    scopes = source_intent_scopes(body)
    config_assignment = scopes["config_scope"]["assignment"]
    ranges = {(0, len(message))}
    explicit_ranges = {(v["start"], v["end"]) for v in explicit_persona_ranges(body)["ranges"]}
    ranges.update(explicit_ranges)
    for match in re.finditer(r"[^\n。！？!?]+[。！？!?]?", message):
        ranges.add(match.span())
        for separator in re.finditer(r"[:：]", match.group()):
            ranges.add((match.start() + separator.end(), match.end()))
    for match in re.finditer(r'"([^"\n]*)"|“([^”\n]*)”|「([^」\n]*)」', message):
        for group in (1, 2, 3):
            if match.group(group) is not None:
                ranges.add(match.span(group))
    decoder = json.JSONDecoder()
    for offset, char in enumerate(message):
        if char == "{":
            try:
                _, end = decoder.raw_decode(message, offset)
                ranges.add((offset, end))
            except ValueError:
                pass
    assignment_rhs_ranges = []
    for match in re.finditer(r"config[^\n=]*=\s*(?=\{)", message):
        start = match.end()
        try:
            _, end = decoder.raw_decode(message, start)
            _object(message[start:end])
            assignment_rhs_ranges.append((start, end))
        except ValueError:
            pass
    items = []
    for start, end in sorted(ranges):
        preserve_exact = (start, end) in explicit_ranges
        while not preserve_exact and start < end and message[start].isspace():
            start += 1
        while not preserve_exact and end > start and message[end - 1].isspace():
            end -= 1
        if start == end:
            continue
        text = message[start:end]
        kind = "text"
        try:
            _object(text)
            kind = "json_object"
        except ValueError:
            pass
        item = {"kind": kind, "start": start, "end": end, "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text}
        if kind == "json_object" and not (
            config_assignment
            and config_assignment["path"] == []
            and config_assignment["start"] == start
            and config_assignment["end"] == end
        ):
            assignment = re.search(r"(?<![A-Za-z0-9_.])(config(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\s*=\s*$", message[:start])
            if assignment:
                path = assignment.group(1).split(".")[1:]
                if any(v in planner.builder_patch.FORBIDDEN for v in path):
                    continue
                path_text = assignment.group(1)
                item.update(
                    kind="config_assignment",
                    path=path,
                    path_span={
                        "start": assignment.start(1),
                        "end": assignment.end(1),
                        "sha256": hashlib.sha256(path_text.encode()).hexdigest(),
                    },
                )
            elif re.search(r"config[^\n。;；]*=\s*$", message[:start]):
                # Explicit but unsupported/ambiguous path must never flatten the value.
                continue
        item["literal_ref"] = digest({"message_sha256": hashlib.sha256(message.encode()).hexdigest(), **item})
        if item not in items:
            items.append(item)
    assigned_ranges = assignment_rhs_ranges
    items = [v for v in items if v["kind"] != "json_object" or not any(a < v["start"] < v["end"] <= b for a, b in assigned_ranges)]
    if len(items) > 128:
        raise StageError("Original literal catalog exceeds bound; clarification required")
    return shorten_literal_references(items)


def shorten_literal_references(items):
    """Non-authority lookup handles; collisions never choose or deduplicate."""
    result = deepcopy(items)
    seen = set()
    for item in result:
        full = item["literal_ref"]
        if not isinstance(full, str) or len(full) != 64 or any(c not in "0123456789abcdef" for c in full):
            raise StageError("Full source literal digest invalid")
        short = full[:16]
        if short in seen:
            raise StageError("Literal reference prefix collision")
        seen.add(short)
        item["literal_ref"] = short
    return result


def native_to_requirements(value, plan_input):
    native = NativeRequirements.model_validate(value)
    scopes = source_intent_scopes(plan_input)
    if not recording_allowed(plan_input):
        raise StageError("Explicit source roles require clarification")
    if scopes["execution_scope"]["status"] == "unique" and native.execution != scopes["execution_scope"]["execution"]:
        raise StageError("Execution differs from explicit source role")
    if scopes["config_scope"]["status"] == "unique" and native.config_merge_ref != _config_source_ref(plan_input, scopes):
        raise StageError("Config differs from explicit whole source role")
    role = persona_role_scope(plan_input)
    if role["status"] in {"malformed", "ambiguous"} or (role["status"] == "unique" and native.persona_ref != role["persona_ref"]):
        raise StageError("Explicit persona reference does not match source role")
    items = literal_catalog(plan_input)

    def resolve(ref, config=False):
        if ref is None:
            return None
        matches = [
            item
            for item in items
            if item["literal_ref"] == ref
            and (
                (config and item["kind"] in {"json_object", "config_assignment"} and eligible_config_item(item, scopes))
                or (not config and item["kind"] != "config_assignment")
            )
        ]
        if len(matches) != 1:
            raise StageError("Native literal reference is not current and unique")
        keys = ("start", "end", "sha256", "path_span", "path") if matches[0]["kind"] == "config_assignment" else ("start", "end", "sha256")
        return {key: matches[0][key] for key in keys}

    return {
        "protocol": "builder-staged-requirements-v1",
        "input_digest": digest(original(plan_input)),
        "execution": native.execution,
        "rag_generation": native.rag_generation,
        "persona_span": (
            {k: v for k, v in resolve(native.persona_ref).items() if k in {"start", "end", "sha256"}}
            if native.persona_ref is not None
            else None
        ),
        "config_merge_span": resolve(native.config_merge_ref, True),
    }


def record_requirements(value, plan_input):
    """Pure ToolBroker result for a versioned record_requirements tool, not DB state."""
    req, _, _, _ = validate_requirements(native_to_requirements(value, plan_input), plan_input)
    frozen = req.model_dump(mode="json")
    return {
        "protocol": "builder-staged-requirements-observed-v1",
        "requirements": frozen,
        "requirements_digest": digest(frozen),
        "selection_is_authorization": False,
        "executes_actions": False,
    }


def requirements_from_observations(plan_input, observations):
    records = [value["result"] for value in observations if value["tool_name"] == "record_requirements"]
    if len(records) != 1:
        raise StageError("Exactly one actual requirements tool result required")
    value = records[0]
    if (
        type(value) is not dict
        or set(value) != {"protocol", "requirements", "requirements_digest", "selection_is_authorization", "executes_actions"}
        or value["protocol"] != "builder-staged-requirements-observed-v1"
        or value["selection_is_authorization"] is not False
        or value["executes_actions"] is not False
    ):
        raise StageError("Requirements observation invalid")
    req, _, _, _ = validate_requirements(value["requirements"], plan_input)
    if digest(req.model_dump(mode="json")) != value["requirements_digest"]:
        raise StageError("Requirements observation digest changed")
    return req.model_dump(mode="json")


def resource_observations(observations):
    """Strict full stage sequence before projecting actual directory results."""
    names = {"read_current_draft", "discover_models", "discover_rag", "discover_tools"}
    seen_record = False
    seen_read = False
    result = []
    for value in observations:
        if type(value) is not dict or set(value) != {"tool_name", "result"} or type(value["result"]) is not dict:
            raise StageError("Stage observation envelope invalid")
        name = value["tool_name"]
        if name == "read_current_draft":
            if seen_read or seen_record:
                raise StageError("Read must be first and unique")
            seen_read = True
        elif name == "record_requirements":
            if not seen_read or seen_record:
                raise StageError("Read then exactly one requirements record required")
            seen_record = True
        elif name in names:
            if not seen_record:
                raise StageError("Requirements must precede discovery")
        else:
            raise StageError("Unknown or unsupported stage observation")
        if name in names:
            result.append(deepcopy(value))
    return result


def compile_proposal_tool(arguments, plan_input, observations):
    """Drop-in pure branch of managed bridge's proposal tool for a future profile.

    Prior record_requirements and discovery must be actual paired Broker results.
    Caller keeps current human/source checks before and after this pure function.
    """
    if type(arguments) is not dict or set(arguments) != {"selection"}:
        raise StageError("Proposal tool only accepts an observed reference selection")
    requirements = requirements_from_observations(plan_input, observations)
    plan, evidence = compile_selection(requirements, arguments["selection"], plan_input, resource_observations(observations))
    evidence["full_observations_digest"] = digest(observations)
    return plan, evidence


def native_requirements_schema():
    """Static raw tool contract. Contextual keep remains gated by baseline."""
    return shared_requirement_schema(NativeRequirements.model_json_schema(), baseline=True)


def prompt_literal_catalog(plan_input):
    """Readable exact source literals without repeated span/hash metadata.

    Every omitted derived value is reconstituted by literal_catalog(original).
    Full original request and real historical arguments/results remain unchanged.
    """
    return [
        {"literal_ref": v["literal_ref"], "kind": v["kind"], "text": v["text"], **({"path": deepcopy(v["path"])} if "path" in v else {})}
        for v in literal_catalog(plan_input)
    ]


def full_literal_catalog(plan_input):
    """Reconstitute original 64-hex source references without lookup ambiguity."""
    body = original(plan_input)
    source = hashlib.sha256(body["message"].encode()).hexdigest()
    return [
        {**item, "literal_ref": digest({"message_sha256": source, **{k: v for k, v in item.items() if k != "literal_ref"}})}
        for item in literal_catalog(body)
    ]


def literal_projection_binding(plan_input):
    return {
        "contract": "readable-source-literals-short-ref-v3",
        "original_digest": digest(original(plan_input)),
        "full_catalog_digest": digest(full_literal_catalog(plan_input)),
        "short_catalog_digest": digest(literal_catalog(plan_input)),
        "projected_catalog_digest": digest(prompt_literal_catalog(plan_input)),
    }
