"""Independent v22 source/candidate checks; no Runtime imports or authority cache.

Current resource arguments are PRIVATE service inputs obtained by authenticated
providers, never fields copied out of compilation_evidence. Runtime additionally
verifies the actual RunEvent trajectory and execution-choice table digest.
"""

from __future__ import annotations

import asyncio
import re
from copy import deepcopy

import httpx
from fastapi import HTTPException

from ai_contract import builder_human_sources_v1 as sources
from ai_contract.builder_context_transport import ContextProofUnavailable
from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from console_api import builder_model_profiles, builder_planning_context, builder_rag_candidates_v3, db
from console_api import builder_multiturn_tool_callbacks_v1 as records
from console_api import builder_planning_context as context
from console_api.auth import Role
from console_api.builder_contracts import DraftPayload
from console_api.capability_catalog import _identity, _runtime_base, _token

_transport = None
AUTHORIZATION_WALL_SECONDS = 15
CANDIDATE_WALL_SECONDS = 90

PROTOCOL = "builder-human-tools-proposal-callback-v1"
DEFAULT = {"system_prompt": "", "model_alias": "default-chat", "harness": None, "config": {"tools": []}}
PROOF_KEYS = {
    "protocol",
    "compiler_version",
    "requirements",
    "resolved_tool_operation",
    "typed_declaration",
    "compiled_intent",
    "execution_lowering",
    "input_digest",
    "full_observations_digest",
    "candidate_digest",
    "postprocessing_repair",
    "executes_actions",
    "confirmable",
    "selection_is_authorization",
}


def _equal(a, b):
    return sources.canonical(a) == sources.canonical(b)


def _require(condition):
    if not condition:
        raise sources.SourceError("BUILDER_MULTITURN_CANDIDATE_SOURCE_CHANGED")


def _merge(base, update):
    value = deepcopy(base)
    for key, item in update.items():
        value[key] = _merge(value[key], item) if type(item) is dict and type(value.get(key)) is dict else deepcopy(item)
    return value


def _scope(bundle):
    value = bundle["scope"]
    return {
        "tenant_id": value["tenant_id"],
        "subject": "human:" + value["user_id"],
        **{k: value[k] for k in ("session_id", "agent_id", "version", "session_revision", "baseline_digest")},
    }


def tools_from_current_catalog(bundle, gateway, descriptor, *, requested_names=None):
    """Intersect fresh Gateway policy with fresh Runtime descriptors (not native).

    Descriptor wire is explicit and fail closed until parent provides it. This
    function never treats the descriptors' classification as Gateway permission.
    """
    if descriptor is None:
        raise HTTPException(503, "Current Runtime tool profile unavailable")
    _require(
        type(descriptor) is dict
        and set(descriptor)
        == {"protocol", "tenant_id", "subject", "profile_id", "rules", "rules_digest", "tools", "quality_profile_available"}
    )
    scope = _scope(bundle)
    _require(
        descriptor["protocol"] == "builder-current-runtime-tool-profile-v1"
        and descriptor["tenant_id"] == scope["tenant_id"]
        and descriptor["subject"] == scope["subject"]
        and descriptor["profile_id"] == "local-readonly-tools-v1"
        and type(descriptor["quality_profile_available"]) is bool
        and type(descriptor["rules"]) is dict
        and sources.digest(descriptor["rules"]) == descriptor["rules_digest"]
        and type(descriptor["tools"]) is list
    )
    _require(
        type(gateway) is dict
        and gateway.get("protocol") == "builder-session-capabilities-v1"
        and gateway.get("status") == "verified_current_catalog"
        and gateway.get("category") == "tools"
        and gateway.get("selection_is_authorization") is False
    )
    for key, expected in {
        "session_id": scope["session_id"],
        "tenant_id": scope["tenant_id"],
        "user_id": scope["subject"][6:],
        "agent_id": scope["agent_id"],
        "version": scope["version"],
    }.items():
        _require(_equal(gateway.get(key), expected))
    catalog = gateway.get("catalog")
    _require(type(catalog) is dict)
    for key, expected in {
        "tenant_id": scope["tenant_id"],
        "subject": scope["subject"],
        "agent_id": scope["agent_id"],
        "version": scope["version"],
        "config_digest": scope["baseline_digest"],
        "source": "gateway_policy_search",
        "degraded": False,
        "complete": False,
        "snapshot_guaranteed": False,
    }.items():
        _require(_equal(catalog.get(key), expected))
    entries = catalog.get("tools")
    _require(type(entries) is list and len(entries) <= 5)
    specs = descriptor["tools"]
    _require(all(type(v) is dict and type(v.get("name")) is str for v in specs))
    _require(len({v["name"] for v in specs}) == len(specs))
    if requested_names is not None:
        records._tool_request({"mode": "selected", "names": requested_names})
    wanted = None if requested_names is None else set(requested_names)
    index, items, names = {v["name"]: v for v in specs}, [], set()
    stable = {k: v for k, v in scope.items() if k != "session_revision"}
    for entry in entries:
        _require(
            type(entry) is dict
            and type(entry.get("name")) is str
            and entry["name"] not in names
            and entry.get("tenant") == scope["tenant_id"]
        )
        names.add(entry["name"])
        if wanted is not None and entry["name"] not in wanted:
            continue
        _require(entry["name"] in {"ticket.search", "ticket.get"} and entry["name"] in index)
        spec = deepcopy(index[entry["name"]])
        _require(
            spec.get("data_class") in {"internal", "public"}
            and spec.get("risk_level") == "read"
            and spec.get("requires_idempotency_key") is False
        )
        for key, expected in {
            "tenant": scope["tenant_id"],
            "decision": "allow",
            "data_class": "public",
            "risk_level": "read",
            "requires_idempotency_key": False,
            "id": spec.get("capability_id"),
            "input_schema": spec.get("input_schema"),
            "supports_dry_run": spec.get("supports_dry_run"),
        }.items():
            _require(_equal(entry.get(key), expected))
        spec["data_class"] = "public"
        items.append(
            {
                "name": spec["name"],
                "spec": spec,
                "spec_digest": sources.digest(spec),
                "reference": sources.digest({"scope": stable, "spec": spec})[:16],
            }
        )
    _require(wanted is None or {v["name"] for v in items} == wanted)
    _require(len({v["reference"] for v in items}) == len(items))
    value = {
        "protocol": "builder-current-local-readonly-tools-v1",
        "scope": scope,
        "items": items,
        "quality_profile_available": descriptor["quality_profile_available"],
        "gateway_catalog_digest": sources.digest(gateway),
        "normalization_origin": "current-signed-gateway-local-readonly-intersection-v1",
        "profile_ref": sources.digest({"scope": stable, "items": items, "rules": descriptor["rules"]})[:16],
        "selection_is_authorization": False,
    }
    return {**value, "observation_digest": sources.digest(value)}


def _tools_current_equal(observed, current):
    # Original catalog checked_at is evidence, not a stable permission field.
    # Retain its digest in the proof; compare all actual authorization/spec data.
    if type(observed) is not dict or type(current) is not dict or set(observed) != set(current):
        return False
    for value in (observed, current):
        raw = {k: v for k, v in value.items() if k != "observation_digest"}
        if value.get("observation_digest") != sources.digest(raw):
            return False
        digest = value.get("gateway_catalog_digest")
        if type(digest) is not str or re.fullmatch("[a-f0-9]{64}", digest) is None:
            return False
        if value.get("normalization_origin") != "current-signed-gateway-local-readonly-intersection-v1":
            return False
    excluded = {"gateway_catalog_digest", "observation_digest"}
    return _equal({k: v for k, v in observed.items() if k not in excluded}, {k: v for k, v in current.items() if k not in excluded})


def _resources_equal(first, second):
    if not _equal(first["current_execution"], second["current_execution"]):
        return False
    a, b = first["current_tools"], second["current_tools"]
    return a is None and b is None or _tools_current_equal(a, b)


def validate_candidate(bundle, plan_input, envelope, selection, candidate, *, current_execution=None, current_tools=None):
    """Return verified full4 without changing it. Never accept a repair candidate.

    current_execution: private current {selection,execution,profile,observation}
    from actual model/RAG factory. current_tools: normalized private intersection
    from tools_from_current_catalog. Neither is read from envelope/proof.
    """
    _require(
        type(envelope) is dict
        and set(envelope) == {"protocol", "record_arguments", "record_result", "observations", "stage_evidence"}
        and envelope["protocol"] == PROTOCOL
    )
    record = records.reconstruct_record(bundle, envelope["record_arguments"], plan_input)
    _require(_equal(record, envelope["record_result"]))
    _require(
        type(selection) is dict
        and set(selection) == {"requirements_digest", "execution_selection", "tool_selection"}
        and selection["requirements_digest"] == record["requirements_digest"]
    )
    mode, generation = record["execution"], record["rag_generation"]
    choice = {"chat": "chat.default", "keep": "keep_current", "standalone": "standalone.local_generation"}.get(mode)
    if mode == "rag":
        choice = "rag.keyword" if generation == "keyword" else "rag.neural_generation." + generation
    _require(selection["execution_selection"] == choice)
    observations = envelope["observations"]
    _require(type(observations) is list and 2 <= len(observations) <= 5)
    names, normalized = [], []
    expected_results = {"read_current_draft": {"baseline": plan_input.get("baseline")}, "record_requirements": record}
    request = record["record"]["tool_field"]["request"]
    required = ["read_current_draft", "record_requirements"]
    resource_name = "discover_models" if mode == "standalone" else "discover_rag" if mode == "rag" else None
    if resource_name:
        if current_execution is None:
            raise HTTPException(503, "Current execution profile unavailable")
        _require(
            type(current_execution) is dict
            and set(current_execution) == {"selection", "execution", "profile", "observation"}
            and current_execution["selection"] == choice
        )
        required.append(resource_name)
        expected_results[resource_name] = current_execution["observation"]
    if request["mode"] == "selected":
        if current_tools is None:
            raise HTTPException(503, "Current tool profile unavailable")
        required.append("discover_tools")
        expected_results["discover_tools"] = current_tools
    for item in observations:
        _require(type(item) is dict and set(item) == {"tool_name", "result"})
        name = item["tool_name"]
        _require(type(name) is str and name in required and name not in names)
        _require(
            _tools_current_equal(item["result"], expected_results[name])
            if name == "discover_tools"
            else _equal(item["result"], expected_results[name])
        )
        names.append(name)
        normalized.append({"tool_name": name, "result": record["record"] if name == "record_requirements" else item["result"]})
    _require(names[:2] == required[:2] and set(names) == set(required))
    observed_tools = next((v["result"] for v in observations if v["tool_name"] == "discover_tools"), None)
    baseline = plan_input.get("baseline")
    draft = deepcopy(DEFAULT if baseline is None else baseline)
    _require(type(draft) is dict and set(draft) == set(DEFAULT) and type(draft["config"]) is dict)
    fields = record["record"]["human_fields"]["fields"]
    config = fields["config_merge"] or {}
    _require(type(config) is dict)
    if fields["persona"] is not None:
        draft["system_prompt"] = fields["persona"]
    native = {
        "decision": "propose",
        "execution": {"selection": choice},
        "persona": {"kind": "keep"} if fields["persona"] is None else {"kind": "set", "value": fields["persona"]},
        "harness": {"kind": "keep"},
        "config": {"kind": "merge", "value": config} if config else {"kind": "keep"},
        "question": None,
    }
    if mode == "chat":
        _require(
            draft["harness"] in {None, "mock"}
            and not ({"synthetic_rag", "local_generation", "draft_tools", "draft_lifecycle", "quality_governed"} & set(draft["config"]))
        )
        execution = {"kind": "alias", "model_alias": "default-chat"}
        draft["model_alias"] = "default-chat"
    elif mode == "keep":
        _require(baseline is not None)
        execution = {"kind": "keep"}
    else:
        profile, execution = current_execution["profile"], current_execution["execution"]
        _require(type(profile) is dict and type(profile.get("config")) is dict)
        _require(type(execution) is dict and execution.get("kind") == ("verified_model" if mode == "standalone" else "verified_rag"))
        _require(
            draft["harness"] in {None, "mock"}
            and draft["config"].get("data_class", "public") == "public"
            and draft["config"].get("tools", []) == []
            and request["mode"] in {"keep", "none"}
        )
        protected = {
            "local_generation",
            "synthetic_rag",
            "draft_tools",
            "quality_tools",
            "draft_lifecycle",
            "quality_governed",
            "rag",
            "retrieval_config",
            "knowledge",
            "retrieval",
        }
        owned_key = "local_generation" if mode == "standalone" else "synthetic_rag"
        for key in protected & set(draft["config"]):
            _require(key == owned_key and _equal(draft["config"][key], profile["config"].get(key)))
        _require(not (set(config) & set(profile["config"])))
        draft.update(model_alias=profile["model_alias"], harness=profile["harness"])
        draft["config"].update(deepcopy(profile["config"]))
    lowered = {**deepcopy(native), "execution": deepcopy(execution)}
    declaration = deepcopy(lowered)
    draft["config"] = _merge(draft["config"], config)
    selected = selection["tool_selection"]
    _require(type(selected) is dict and selected.get("mode") == request["mode"])
    resolved = {"mode": request["mode"]}
    if request["mode"] != "keep":
        _require(not ({"tools", "quality_tools"} & set(config)))
    if request["mode"] == "selected":
        _require(set(selected) == {"mode", "profile_ref", "references"} and current_tools["quality_profile_available"] is True)
        _require(_equal(current_tools["scope"], _scope(bundle)) and selected["profile_ref"] == current_tools["profile_ref"])
        matches = [next((v for v in current_tools["items"] if v["name"] == name), None) for name in request["names"]]
        _require(all(v is not None for v in matches) and selected["references"] == [v["reference"] for v in matches])
        resolved.update(
            names=request["names"],
            profile_ref=selected["profile_ref"],
            references=selected["references"],
            observation_digest=observed_tools["observation_digest"],
        )
        _require(
            mode in {"chat", "keep"}
            and draft["harness"] in {None, "mock"}
            and draft["config"].get("data_class", "public") == "public"
            and not (
                {
                    "local_generation",
                    "synthetic_rag",
                    "skills",
                    "hooks",
                    "discovery",
                    "summaries",
                    "user_input",
                    "parallel_tool_calls",
                    "resource_mounts",
                    "knowledge",
                    "retrieval",
                    "rag",
                    "pipeline",
                    "quality_governed",
                }
                & set(draft["config"])
            )
        )
        _require("quality_tools" not in draft["config"] or _equal(draft["config"]["quality_tools"], {"policy": "local-readonly-tools-v1"}))
        draft["config"].update(tools=deepcopy(request["names"]), quality_tools={"policy": "local-readonly-tools-v1"})
    else:
        _require(set(selected) == {"mode"})
        if request["mode"] in {"none", "inherit"} and mode in {"chat", "keep"}:
            _require("quality_tools" not in draft["config"])
            if request["mode"] == "none":
                draft["config"]["tools"] = []
            else:
                _require(not ({"local_generation", "synthetic_rag"} & set(draft["config"])))
                draft["config"].pop("tools", None)
    if mode in {"chat", "keep"} and request["mode"] != "keep":
        declaration["config"] = {"kind": "replace", "value": deepcopy(draft["config"])}
    # No opaque source object may introduce an unobserved model/tool capability.
    if not resource_name:
        for key in ("local_generation", "synthetic_rag"):
            _require(_equal(draft["config"].get(key), (baseline or DEFAULT)["config"].get(key)))
    if request["mode"] == "keep":
        for key in ("tools", "quality_tools"):
            _require(
                (key in draft["config"]) == (key in (baseline or DEFAULT)["config"])
                and _equal(draft["config"].get(key), (baseline or DEFAULT)["config"].get(key))
            )
    _require(type(candidate) is dict and _equal(candidate, draft))
    DraftPayload.model_validate(candidate)
    proof = envelope["stage_evidence"]
    _require(type(proof) is dict and set(proof) == PROOF_KEYS)
    for key, value in {
        "protocol": "builder-human-tools-composer-v1",
        "compiler_version": "builder-staged-intent-v4",
        "requirements": record["record"],
        "resolved_tool_operation": resolved,
        "typed_declaration": declaration,
        "compiled_intent": declaration,
        "input_digest": sources.digest(plan_input),
        "full_observations_digest": sources.digest(normalized),
        "candidate_digest": sources.digest(draft),
        "postprocessing_repair": False,
        "executes_actions": False,
        "confirmable": False,
        "selection_is_authorization": False,
    }.items():
        _require(_equal(proof[key], value))
    lowering = proof["execution_lowering"]
    _require(
        type(lowering) is dict
        and set(lowering)
        == {
            "native_intent",
            "lowered_intent",
            "execution_choice_version",
            "execution_choice_contract_digest",
            "execution_choice_digest",
            "lowering_policy",
            "postprocessing_repair",
        }
    )
    _require(
        _equal(lowering["native_intent"], native)
        and _equal(lowering["lowered_intent"], lowered)
        and lowering["lowering_policy"] == "explicit-observed-selection-v1"
        and lowering["postprocessing_repair"] is False
        and lowering["execution_choice_version"] == "builder-observed-execution-choices-v4"
        and lowering["execution_choice_contract_digest"] == "caac7646a310cf9fe884e175521eef13d10be7dfe9a8fd5a3acbdf6d7707601b"
    )
    _require(
        all(
            type(lowering[k]) is str and re.fullmatch("[a-f0-9]{64}", lowering[k])
            for k in ("execution_choice_contract_digest", "execution_choice_digest")
        )
    )
    return deepcopy(draft)


async def authorize_callback(sid, tid, body, request, op):
    """Fresh whole-ledger authorization; no tool, save or state transition."""
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    token = _token(request)
    packet = {
        "protocol": "managed-builder-authorization-v1",
        "session_id": sid,
        "turn_id": tid,
        "operator_role": op.role.name,
        "body": body.model_dump(mode="json"),
    }
    try:
        async with asyncio.timeout(AUTHORIZATION_WALL_SECONDS):
            await _identity(token, op)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            initial = await records._fresh(sid, tid, body, op)
            await _identity(token, op)
            current = await records._fresh(sid, tid, body, op)
            if not _equal(initial, current):
                records.invalid()
    except TimeoutError as exc:
        raise HTTPException(503, "Managed authorization deadline exceeded") from exc
    return {
        "protocol": "managed-builder-authorization-result-v1",
        "run_id": body.run_id,
        "session_id": sid,
        "turn_id": tid,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "definition_digest": body.definition_digest,
        "authorized": True,
        "source_digest": sources.digest(initial),
    }


def execution_from_current_catalog(record, observation):
    """Select exactly one current verified factory profile; no model alias guess."""
    mode, generation = record["execution"], record["rag_generation"]
    if mode not in {"standalone", "rag"}:
        return None
    _require(type(observation) is dict)
    if mode == "standalone":
        _require(
            observation.get("status") == "verified_matches" and type(observation.get("items")) is list and len(observation["items"]) == 1
        )
        profile = observation["items"][0]
        _require(
            type(profile) is dict
            and profile.get("profile_id") == "local-standalone-generation-v1"
            and profile.get("model_alias") == "local-qwen"
            and profile.get("harness") == "mock"
            and type(profile.get("manifest_digest")) is str
            and re.fullmatch("[a-f0-9]{64}", profile["manifest_digest"])
        )
        _require(
            _equal(
                profile.get("config"),
                {
                    "data_class": "public",
                    "tools": [],
                    "local_generation": {"policy": "locked-local-chat-v1", "model_digest": profile["manifest_digest"]},
                },
            )
        )
        choice, execution = "standalone.local_generation", {"kind": "verified_model", "profile_id": profile["profile_id"]}
    else:
        choice = "rag.keyword" if generation == "keyword" else "rag.neural_generation." + generation
        _require(observation.get("protocol") == "managed-builder-rag-discovery-v2")
        _require(observation.get("generation") == ("legacy" if generation == "keyword" else generation))
        ctx = observation.get("context")
        _require(type(ctx) is dict and ctx.get("status") == "verified_matches" and type(ctx.get("items")) is list)
        matches = [
            v
            for v in ctx["items"]
            if type(v) is dict
            and type(v.get("profile")) is dict
            and v["profile"].get("mode") == ("keyword" if generation == "keyword" else "neural_generation")
        ]
        _require(len(matches) == 1)
        item = matches[0]
        profile = item["profile"]
        _require(item.get("profile_ref") == sources.digest(profile))
        synthetic = profile.get("config", {}).get("synthetic_rag", {})
        actual = synthetic.get("generation", {})
        policies = {
            "structured_v2": "bounded-cited-chat-json-v2",
            "structured_v3": "bounded-cited-chat-json-v3",
            "structured_14b_v4": "bounded-cited-chat-json-14b-v4",
        }
        if generation in policies:
            _require(type(actual) is dict and actual.get("policy") == policies[generation])
        else:
            _require(type(actual) is dict and "policy" not in actual)
        execution = {"kind": "verified_rag", "profile_ref": item["profile_ref"]}
    return {"selection": choice, "execution": execution, "profile": deepcopy(profile), "observation": deepcopy(observation)}


async def current_resources(initial, request, op, record):
    """Only real current service reads; no evidence-owned descriptor/readiness."""
    scope = initial["bundle"]["scope"]
    sid = scope["session_id"]
    mode, generation = record["execution"], record["rag_generation"]
    execution, tool_observation = None, None
    if mode == "standalone":
        value = await builder_model_profiles.profiles(sid, context.scoped_request(request, {}), op)
        observation = builder_planning_context.project_models(value, sid, op, scope["agent_id"], scope["version"])
        execution = execution_from_current_catalog(record, observation)
    elif mode == "rag":
        strategy = "legacy" if generation == "keyword" else generation
        query = initial["planner_input"]["message"]
        value = await builder_rag_candidates_v3.build_candidates(
            sid, context.scoped_request(request, {}), op, generation=strategy, query=query
        )
        observation = builder_rag_candidates_v3.planning_observation(
            value, sid=sid, agent=scope["agent_id"], version=scope["version"], op=op, generation=strategy
        )
        execution = execution_from_current_catalog(record, observation)
    req = record["record"]["tool_field"]["request"]
    if req["mode"] == "selected":
        query = " ".join(req["names"])
        gateway = await records.catalogs.tools(sid, context.scoped_request(request, {"query": query, "limit": 5}), query, 5, op)
        try:
            async with httpx.AsyncClient(timeout=10, transport=_transport, follow_redirects=False) as client:
                response = await client.get(
                    _runtime_base() + "/v1/builder/tool-profiles", headers={"Authorization": "Bearer " + _token(request)}
                )
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Current Runtime tool profile unavailable") from exc
        if response.status_code != 200:
            raise HTTPException(
                response.status_code if response.status_code in {401, 403, 409, 503} else 503, "Current Runtime tool profile unavailable"
            )
        if len(response.content) > 65536:
            raise HTTPException(502, "Current Runtime tool profile exceeds budget")
        try:
            descriptor = response.json()
        except ValueError as exc:
            raise HTTPException(502, "Current Runtime tool profile invalid") from exc
        tool_observation = tools_from_current_catalog(initial["bundle"], gateway, descriptor, requested_names=req["names"])
    return {"current_execution": execution, "current_tools": tool_observation}


async def execute_candidate_callback(sid, tid, body, request, op):
    """Signed read-only propose callback. Parent retains final baseline/CAS gates.

    All providers are fixed production functions, not a native/body override.
    Missing readiness/current permission is an HTTP failure, never rejection
    downgraded to a candidate. Runtime separately checks actual RunEvent proof.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if request.query_params or re.fullmatch(r"[a-f0-9]{32}", tid) is None:
        raise HTTPException(400, "Managed scope overrides are not accepted")
    call = body.tool_call
    _require(
        type(call) is dict
        and set(call) == {"name", "arguments"}
        and call["name"] == "propose_selection"
        and type(call["arguments"]) is dict
        and set(call["arguments"]) == {"selection"}
        and body.candidate is not None
        and body.candidate_rejection is None
    )
    if len(sources.canonical(body.model_dump(mode="json")).encode()) > sources.MAX_BYTES:
        raise HTTPException(422, "Managed callback exceeds source budget")
    token = _token(request)
    packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
    try:
        async with asyncio.timeout(CANDIDATE_WALL_SECONDS):
            await _identity(token, op)
            try:
                if len(request.headers.getlist(HEADER)) != 1:
                    raise ValueError("One origin proof required")
                verify_packet(request.headers.get(HEADER), packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
            except ContextProofUnavailable as exc:
                raise HTTPException(503, "Managed origin proof unavailable") from exc
            except ValueError as exc:
                raise HTTPException(403, "Managed origin proof invalid") from exc
            initial = await records._fresh(sid, tid, body, op)
            env = body.compilation_evidence
            _require(type(env) is dict and "record_arguments" in env)
            recorded = records.reconstruct_record(initial["bundle"], env["record_arguments"], initial["planner_input"])
            resources = await current_resources(initial, request, op, recorded)
            value = body.candidate.model_dump(mode="json") if hasattr(body.candidate, "model_dump") else body.candidate
            verified = validate_candidate(
                initial["bundle"], initial["planner_input"], env, call["arguments"]["selection"], value, **resources
            )
            await _identity(token, op)
            current = await records._fresh(sid, tid, body, op)
            if not _equal(initial, current):
                records.invalid()
            # Re-read current policy/catalog, not a first-read authorization cache.
            fresh_resources = await current_resources(current, request, op, recorded)
            if not _resources_equal(resources, fresh_resources):
                records.invalid()
            await _identity(token, op)
            if not _equal(current, await records._fresh(sid, tid, body, op)):
                records.invalid()
            # Parent integration: persist only the independently verified original
            # proof; final proposal and draft saves remain explicit human actions.
            async with db.SessionLocal() as audit_session:
                original_turn = await audit_session.get(db.BuilderConversationTurn, tid)
                await attach_original_witness(
                    audit_session, original_turn, initial=initial, envelope=env,
                    selection=call["arguments"]["selection"], candidate=verified,
                    resources=fresh_resources, op=op)
                await audit_session.commit()
    except sources.SourceError as exc:
        raise HTTPException(409, "Managed candidate source changed or is invalid") from exc
    except TimeoutError as exc:
        raise HTTPException(503, "Managed candidate verification deadline exceeded") from exc
    result = {"candidate": verified, "candidate_digest": sources.digest(verified), "confirmable": False, "executes_actions": False}
    return {
        "protocol": "managed-builder-tool-observation-v1",
        "session_id": sid,
        "turn_id": tid,
        "run_id": body.run_id,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "definition_digest": body.definition_digest,
        "tool_name": "propose_selection",
        "result": result,
        "result_digest": sources.digest(result),
    }


async def attach_original_witness(session, turn, *, initial, envelope, selection, candidate, resources, op):
    """Explicit parent audit-write hook; caller controls commit/rollback.

    This is NOT invoked implicitly by execute_candidate_callback. At its verified
    success boundary parent passes initial/env/call.selection/verified/fresh_resources
    and a freshly loaded original Turn from its audit transaction. The only write
    adds managed_proposal_witness to that SAME planning Turn; no action/draft/Run.
    """
    from sqlalchemy import and_, exists, func, select, update

    from console_api import builder_multiturn_confirm_v1 as confirmation
    from console_api import builder_sessions as sessions
    
    if op.role < Role.ADMIN or not isinstance(turn, db.BuilderConversationTurn):
        raise HTTPException(403, "Owned original Turn required")
    bundle = initial["bundle"]
    scope, sid, tid = bundle["scope"], bundle["scope"]["session_id"], bundle["current_turn_id"]
    if (turn.id, turn.session_id, turn.tenant_id, turn.user_id) != (tid, sid, op.tenant, op.user):
        raise HTTPException(404, "Owned original Turn unavailable")
    await session.refresh(turn)
    target = await sessions.owned_session(session, sid, op)
    fresh = await records.reader.read_source_bundle(session, sid, tid, op)
    _require(
        _equal(fresh, bundle)
        and turn.state == "planning"
        and turn.result is None
        and _equal(turn.input.get("managed_run"), initial["binding"])
        and _equal(turn.input.get("planner_input"), initial["planner_input"])
    )
    witness = confirmation.make_witness(initial, envelope, selection, candidate, **resources)
    original = deepcopy(turn.input)
    if "managed_proposal_witness" in original:
        _require(_equal(original["managed_proposal_witness"], witness))
        return deepcopy(witness)
    rows = list(
        (
            await session.scalars(
                select(db.BuilderConversationTurn)
                .where(db.BuilderConversationTurn.session_id == sid)
                .order_by(db.BuilderConversationTurn.created_at, db.BuilderConversationTurn.id)
                .limit(sources.MAX_TURNS + 1)
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    baseline = await sessions.target_baseline(session, op, target.agent_id, target.version)
    _require(_equal(records.reader.build_source_bundle(target, turn, rows, baseline), bundle))
    expected = {"system_prompt", "model_alias", "harness", "config"}
    target_version = select(db.AgentVersion.id).where(
        db.AgentVersion.tenant_id == op.tenant, db.AgentVersion.agent_id == scope["agent_id"], db.AgentVersion.version == scope["version"]
    )
    if baseline is None:
        baseline_condition = ~exists(target_version)
    else:
        _require(initial["binding"]["baseline_digest"] == sources.digest(baseline))
        baseline_condition = exists(
            target_version.where(
                db.AgentVersion.revision == baseline["revision"],
                db.AgentVersion.status == baseline["status"],
                *[
                    (
                        confirmation._json_condition(db.AgentVersion.config, baseline[key])
                        if key == "config"
                        else getattr(db.AgentVersion, key).is_(None)
                        if baseline[key] is None
                        else getattr(db.AgentVersion, key) == baseline[key]
                    )
                    for key in expected
                ],
            )
        )
    actor_condition = True
    if op.role == Role.ADMIN:
        actor_condition = ~exists(
            select(db.Agent.id).where(db.Agent.tenant_id == op.tenant, db.Agent.agent_id == scope["agent_id"])
        ) | exists(
            select(db.UserAgent.id).where(
                db.UserAgent.tenant_id == op.tenant, db.UserAgent.user == op.user, db.UserAgent.agent_id == scope["agent_id"]
            )
        )
    history = [
        exists(
            select(db.BuilderConversationTurn.id)
            .where(
                db.BuilderConversationTurn.id == row.id,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
                db.BuilderConversationTurn.input == deepcopy(row.input),
                db.BuilderConversationTurn.input_digest == row.input_digest,
                db.BuilderConversationTurn.state == row.state,
                confirmation._json_condition(db.BuilderConversationTurn.result, deepcopy(row.result)),
                db.BuilderConversationTurn.created_at == row.created_at,
            )
            .correlate(None)
        )
        for row in rows
    ]
    count = (
        select(func.count())
        .select_from(db.BuilderConversationTurn)
        .where(db.BuilderConversationTurn.session_id == sid)
        .correlate(None)
        .scalar_subquery()
    )
    session_condition = exists(
        select(db.BuilderSession.id).where(
            db.BuilderSession.id == sid,
            db.BuilderSession.tenant_id == op.tenant,
            db.BuilderSession.user_id == op.user,
            db.BuilderSession.agent_id == scope["agent_id"],
            db.BuilderSession.version == scope["version"],
            db.BuilderSession.revision == scope["session_revision"],
            db.BuilderSession.pending_action_id.is_(None),
        )
    )
    changed = await session.execute(
        update(db.BuilderConversationTurn)
        .where(
            db.BuilderConversationTurn.id == tid,
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant,
            db.BuilderConversationTurn.user_id == op.user,
            db.BuilderConversationTurn.input == original,
            db.BuilderConversationTurn.input_digest == turn.input_digest,
            db.BuilderConversationTurn.state == "planning",
            confirmation._json_condition(db.BuilderConversationTurn.result, None),
            and_(session_condition, baseline_condition, actor_condition, count == len(rows), *history),
        )
        .values(input={**original, "managed_proposal_witness": witness})
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        raise HTTPException(409, "Original candidate source changed before audit attachment")
    return deepcopy(witness)
