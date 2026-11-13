"""Independent Runtime producer vs Console source reconstruction; no models."""

from copy import deepcopy
from functools import partial

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from test_builder_multiturn_tool_callbacks_v1 import owned as owned_fixture  # noqa: F401

from ai_contract import builder_human_sources_v1 as sources
from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from console_api import builder_managed_tools as route
from console_api import builder_multiturn_candidate_v1 as candidate
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import builder_staged_tool_policy_v6 as policy
from runtime.execution import builder_tool_intent_v1 as tools
from runtime.quality import tool_evidence


@pytest.fixture
def owned(owned_fixture):  # noqa: F811 - pytest fixture dependency injection
    return owned_fixture


@pytest.fixture
def example(owned):
    op, bundle, plan, record, body, invoke, _, _ = owned
    raw = invoke(body(discover=True))["result"]
    descriptor = {
        "protocol": "builder-current-runtime-tool-profile-v1",
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "profile_id": "local-readonly-tools-v1",
        "rules": deepcopy(tool_evidence.RULES),
        "rules_digest": sources.digest(tool_evidence.RULES),
        "tools": [LOCAL_TOOLS["ticket.search"].model_dump(mode="json")],
        "quality_profile_available": True,
    }
    current = candidate.tools_from_current_catalog(bundle, raw, descriptor)
    actual = tools.observe_gateway_catalog(
        raw, expected_scope=candidate._scope(bundle), local_specs=[LOCAL_TOOLS["ticket.search"]], quality_profile_available=True
    )
    assert sources.canonical(actual) == sources.canonical(current)
    observations = [
        {"tool_name": "read_current_draft", "result": {"baseline": None}},
        {"tool_name": "record_requirements", "result": record},
        {"tool_name": "discover_tools", "result": current},
    ]
    selection = {
        "requirements_digest": record["requirements_digest"],
        "execution_selection": "chat.default",
        "tool_selection": {"mode": "selected", "profile_ref": current["profile_ref"], "references": [current["items"][0]["reference"]]},
    }
    output, proof = policy.compile_observed_intent({"selection": selection}, plan, observations, source_bundle=bundle)
    draft = output.draft.model_dump(mode="json")
    envelope = {
        "protocol": candidate.PROTOCOL,
        "record_arguments": body().tool_call["arguments"],
        "record_result": record,
        "observations": observations,
        "stage_evidence": proof,
    }
    return bundle, plan, envelope, selection, draft, current, raw, descriptor


def test_actual_runtime_full4_and_complete_proof_are_independently_reconstructed(example):
    bundle, plan, envelope, selection, draft, current, _, _ = example
    assert candidate.validate_candidate(bundle, plan, envelope, selection, draft, current_tools=current) == draft
    assert draft["config"] == {"tools": ["ticket.search"], "quality_tools": {"policy": "local-readonly-tools-v1"}}


@pytest.mark.parametrize(
    "change",
    [
        "candidate",
        "typed_flag",
        "record",
        "source",
        "wrong_ref",
        "extra",
        "order",
        "missing",
        "duplicate",
        "proof_declaration",
        "false_authority",
        "stale_catalog",
        "unready",
    ],
)
def test_candidate_record_source_trajectory_and_current_catalog_tamper_rejected(example, change):
    bundle, plan, env, selection, draft, current, _, _ = deepcopy(example)
    if change == "candidate":
        draft["config"]["x_extra"] = True
    elif change == "typed_flag":
        env["stage_evidence"]["postprocessing_repair"] = 0
    elif change == "record":
        env["record_result"]["record"]["human_fields"]["fields"]["persona"] = "changed"
    elif change == "source":
        plan["message"] += " changed"
    elif change == "wrong_ref":
        selection["tool_selection"]["references"] = ["0" * 16]
    elif change == "extra":
        env["stage_evidence"]["model_owned_candidate"] = draft
    elif change == "order":
        env["observations"][0], env["observations"][1] = env["observations"][1], env["observations"][0]
    elif change == "missing":
        env["observations"].pop()
    elif change == "duplicate":
        env["observations"].append(deepcopy(env["observations"][-1]))
    elif change == "proof_declaration":
        env["stage_evidence"]["compiled_intent"]["config"] = {"kind": "keep"}
    elif change == "false_authority":
        env["stage_evidence"]["selection_is_authorization"] = True
    elif change == "stale_catalog":
        current["items"][0]["spec"]["input_schema"]["additionalProperties"] = True
    else:
        current["quality_profile_available"] = False
    with pytest.raises((sources.SourceError, HTTPException)):
        candidate.validate_candidate(bundle, plan, env, selection, draft, current_tools=current)


@pytest.mark.parametrize("change", ["denied", "internal", "wrong_owner", "schema_bool", "local_write", "unavailable", "rules"])
def test_current_gateway_and_runtime_descriptor_intersection_is_not_native_readiness(example, change):
    bundle, _, _, _, _, _, raw, descriptor = deepcopy(example)
    if change == "denied":
        raw["catalog"]["tools"][0]["decision"] = "deny"
    elif change == "internal":
        raw["catalog"]["tools"][0]["data_class"] = "internal"
    elif change == "wrong_owner":
        descriptor["subject"] = "human:bob"
    elif change == "schema_bool":
        raw["catalog"]["tools"][0]["supports_dry_run"] = 1
    elif change == "local_write":
        descriptor["tools"][0]["risk_level"] = "write"
    elif change == "unavailable":
        descriptor = None
    else:
        descriptor["rules"]["max_calls"] = 999
    with pytest.raises((sources.SourceError, HTTPException)):
        candidate.tools_from_current_catalog(bundle, raw, descriptor)


def authorization(c, owned, monkeypatch, *, proof="valid", late=None):
    op, _, _, _, body, _, change, _ = owned
    token = "current-user-token"  # noqa: S105 - synthetic transport credential
    value = route.AuthorizationRequest(run_id=body().run_id, definition_digest=body().definition_digest)
    packet = {
        "protocol": "managed-builder-authorization-v1",
        "session_id": owned[1]["scope"]["session_id"],
        "turn_id": owned[1]["current_turn_id"],
        "operator_role": op.role.name,
        "body": value.model_dump(mode="json"),
    }
    sid, tid = packet["session_id"], packet["turn_id"]
    signature = sign_packet(packet, tenant=op.tenant, subject="human:bob" if proof == "foreign" else "human:" + op.user, session_id=sid)
    calls = 0

    async def identity(credential, who):
        nonlocal calls
        assert credential == token and who == op
        calls += 1
        if calls == 2 and late:
            if late == "identity":
                raise HTTPException(403, "Revoked")
            await change(late)

    monkeypatch.setattr(candidate, "_identity", identity)
    headers = {"X-AI-User-Token": token, HEADER: signature if proof != "bad" else signature + "bad"}
    if proof == "missing":
        headers.pop(HEADER)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        }
    )
    return c.portal.call(partial(candidate.authorize_callback, sid, tid, value, request, op))


def test_authorization_uses_real_whole_original_sqlite_bundle_and_same_run(c, owned, monkeypatch):
    result = authorization(c, owned, monkeypatch)
    assert result["authorized"] is True and result["run_id"] == owned[4]().run_id


@pytest.mark.parametrize("proof", ["missing", "bad", "foreign"])
def test_authorization_hmac_rejected(c, owned, monkeypatch, proof):
    with pytest.raises(HTTPException) as exc:
        authorization(c, owned, monkeypatch, proof=proof)
    assert exc.value.status_code == 403


@pytest.mark.parametrize("late", ["revision", "typed_binding", "pending", "planner_input", "source_pin", "history", "identity"])
def test_authorization_late_source_or_identity_change_rejected(c, owned, monkeypatch, late):
    with pytest.raises(HTTPException) as exc:
        authorization(c, owned, monkeypatch, late=late)
    assert exc.value.status_code == (403 if late == "identity" else 409)


@pytest.fixture
def signed_candidate(c, owned, example, monkeypatch):
    op = owned[0]
    bundle, _, env, selection, draft, _, _, descriptor = example
    base = owned[4]()
    value = route.ToolRequest(
        run_id=base.run_id,
        call_id=base.call_id,
        definition_digest=base.definition_digest,
        tool_call={"name": "propose_selection", "arguments": {"selection": selection}},
        candidate=draft,
        compilation_evidence=env,
    )
    calls = []
    mode = {"change": None}

    async def transport(request):
        assert request.method == "GET" and request.url.path == "/v1/builder/tool-profiles"
        assert request.headers["Authorization"] == "Bearer current-user-token"
        calls.append(request.url.path)
        if mode["change"] == "revoked":
            return httpx.Response(403)
        current = deepcopy(descriptor)
        if len(calls) == 2 and mode["change"] == "readiness":
            current["quality_profile_available"] = False
        if len(calls) == 2 and mode["change"] == "source":
            await owned[6]("typed_binding")
        return httpx.Response(200, json=current)

    async def identity(token, who):
        assert token == "current-user-token" and who == op  # noqa: S105 - synthetic fixture

    monkeypatch.setattr(candidate, "_transport", httpx.MockTransport(transport))
    monkeypatch.setattr(candidate, "_identity", identity)

    def invoke(body=None, proof="valid"):
        body = value if body is None else body
        sid, tid = bundle["scope"]["session_id"], bundle["current_turn_id"]
        packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
        signature = sign_packet(packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
        headers = {"X-AI-User-Token": "current-user-token", HEADER: signature if proof == "valid" else signature + "bad"}
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/",
                "query_string": b"",
                "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            }
        )
        return c.portal.call(partial(candidate.execute_candidate_callback, sid, tid, body, request, op))

    return value, invoke, calls, mode


def test_signed_candidate_uses_actual_gateway_and_current_runtime_descriptor_twice(signed_candidate):
    body, invoke, calls, _ = signed_candidate
    result = invoke()
    assert len(calls) == 2
    assert result["result"]["candidate"] == body.candidate.model_dump(mode="json")
    assert result["result"]["confirmable"] is False and result["result"]["executes_actions"] is False


@pytest.mark.parametrize("change", ["revoked", "readiness", "source"])
def test_signed_candidate_current_permissions_and_source_rechecked(signed_candidate, change):
    _, invoke, _, mode = signed_candidate
    mode["change"] = change
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == (403 if change == "revoked" else 409)


def test_signed_candidate_bad_hmac_never_reads_catalog(signed_candidate):
    _, invoke, calls, _ = signed_candidate
    with pytest.raises(HTTPException) as exc:
        invoke(proof="bad")
    assert exc.value.status_code == 403 and calls == []


def synthetic_case(execution="chat", tool_mode="none", baseline=None):
    from runtime.execution import builder_multiturn_sources_v1 as human
    from runtime.execution import builder_multiturn_tool_sources_v1 as tool_source

    message = (
        "人设逐字为“完整原文助手”；执行模式为"
        + execution
        + '；保留config.x_flags={"enabled":false,"n":1,"ratio":1.0,"empty":null}；工具模式为 '
        + tool_mode
    )
    scope = {
        "tenant_id": "default",
        "user_id": "alice",
        "session_id": "b" * 64,
        "agent_id": "synthetic-target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0 if baseline is None else 1,
        "baseline_digest": sources.digest(baseline),
    }
    turn = {
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "synthetic-turn",
        "request_id": "synthetic-request",
        "state": "planning",
        "message": message,
        "turn_input_digest": "a" * 64,
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [turn], current_turn_id=turn["turn_id"], pending_action_id=None)
    hs = human.selection_schema(bundle)
    hs = {k: (v["const"] if "const" in v else v["enum"][0]) for k, v in hs["properties"].items()}
    ts = tool_source.selection_schema(bundle)
    ts = {k: (v["const"] if "const" in v else v["enum"][0]) for k, v in ts["properties"].items()}
    plan = {"message": message, "history": [], "baseline": baseline, "capabilities": None}
    args = {
        "human_selection": hs,
        "tools_source_selection": ts,
        "execution": execution,
        "rag_generation": "keyword" if execution == "rag" else None,
    }
    record = policy.record_requirements(args, plan, source_bundle=bundle)
    observations = [
        {"tool_name": "read_current_draft", "result": {"baseline": baseline}},
        {"tool_name": "record_requirements", "result": record},
    ]
    current_execution = None
    choice = {"chat": "chat.default", "keep": "keep_current", "standalone": "standalone.local_generation", "rag": "rag.keyword"}[execution]
    if execution == "standalone":
        from runtime.rag import generative_model

        lock = generative_model.public_manifest()
        profile = {
            "profile_id": "local-standalone-generation-v1",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {
                "data_class": "public",
                "tools": [],
                "local_generation": {"policy": "locked-local-chat-v1", "model_digest": lock["manifest_digest"]},
            },
            **{k: lock[k] for k in ("model_id", "revision", "manifest_digest")},
        }
        observation = {"status": "verified_matches", "items": [profile]}
        observations.append({"tool_name": "discover_models", "result": observation})
        current_execution = candidate.execution_from_current_catalog(record, observation)
    if execution == "rag":
        pin = {"document_id": "44444444-5555-4666-8777-888888888888", "version": "1", "sha256": "c" * 64}
        profile = {
            "profile_id": "local-synthetic-keyword-v1",
            "mode": "keyword",
            "document": {**pin, "filename": "synthetic.txt"},
            "model_alias": "default-chat",
            "harness": "mock",
            "config": {"tools": [], "data_class": "public", "synthetic_rag": {**pin, "top_k": 3}},
        }
        ctx = {
            "protocol": "builder-rag-planning-context-v1",
            "status": "verified_matches",
            "items": [{"profile_ref": sources.digest(profile), "profile": profile}],
            "complete": False,
            "selection_is_authorization": False,
        }
        ctx["context_digest"] = sources.digest(ctx)
        observation = {"protocol": "managed-builder-rag-discovery-v2", "generation": "legacy", "context": ctx}
        observations.append({"tool_name": "discover_rag", "result": observation})
        current_execution = candidate.execution_from_current_catalog(record, observation)
    selection = {"requirements_digest": record["requirements_digest"], "execution_selection": choice, "tool_selection": {"mode": tool_mode}}
    output, proof = policy.compile_observed_intent({"selection": selection}, plan, observations, source_bundle=bundle)
    envelope = {
        "protocol": candidate.PROTOCOL,
        "record_arguments": args,
        "record_result": record,
        "observations": observations,
        "stage_evidence": proof,
    }
    return bundle, plan, envelope, selection, output.draft.model_dump(mode="json"), current_execution


@pytest.mark.parametrize("mode", ["none", "inherit", "keep"])
def test_explicit_tool_modes_preserve_typed_source_outer_object(mode):
    bundle, plan, env, selection, draft, execution = synthetic_case(tool_mode=mode)
    assert candidate.validate_candidate(bundle, plan, env, selection, draft, current_execution=execution) == draft
    assert draft["config"]["x_flags"] == {"enabled": False, "n": 1, "ratio": 1.0, "empty": None}
    assert type(draft["config"]["x_flags"]["ratio"]) is float
    assert ("tools" not in draft["config"]) if mode == "inherit" else draft["config"]["tools"] == []


@pytest.mark.parametrize("mode", ["none", "keep"])
def test_actual_locked_model_profile_and_full4_compiler_output_match(mode):
    bundle, plan, env, selection, draft, execution = synthetic_case("standalone", mode)
    assert candidate.validate_candidate(bundle, plan, env, selection, draft, current_execution=execution) == draft
    assert draft["model_alias"] == "local-qwen" and draft["harness"] == "mock"
    missing = deepcopy(env)
    missing["observations"].pop()
    with pytest.raises(sources.SourceError):
        candidate.validate_candidate(bundle, plan, missing, selection, draft, current_execution=execution)


def test_keep_uses_actual_original_baseline_not_default():
    baseline = {"system_prompt": "原人设", "model_alias": "default-chat", "harness": "mock", "config": {"tools": [], "x_old": True}}
    bundle, plan, env, selection, draft, execution = synthetic_case("keep", "keep", baseline)
    assert candidate.validate_candidate(bundle, plan, env, selection, draft, current_execution=execution) == draft
    assert draft["config"]["x_old"] is True and draft["harness"] == "mock"


@pytest.mark.parametrize("mode", ["none", "keep"])
def test_current_rag_factory_profile_full4_and_source_outer_config_match(mode):
    bundle, plan, env, selection, draft, execution = synthetic_case("rag", mode)
    assert candidate.validate_candidate(bundle, plan, env, selection, draft, current_execution=execution) == draft
    changed = deepcopy(execution)
    changed["profile"]["document"]["version"] = "2"
    changed["profile"]["config"]["synthetic_rag"]["version"] = "2"
    with pytest.raises(sources.SourceError):
        candidate.validate_candidate(bundle, plan, env, selection, draft, current_execution=changed)


def test_signed_candidate_deadline_has_no_second_dispatch_or_candidate(signed_candidate, monkeypatch):
    import asyncio

    _, invoke, calls, _ = signed_candidate
    monkeypatch.setattr(candidate, "CANDIDATE_WALL_SECONDS", 0.01)

    async def slow_current(*args):
        await asyncio.sleep(0.05)
        raise AssertionError("deadline did not stop coroutine")

    monkeypatch.setattr(candidate, "current_resources", slow_current)
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == 503 and calls == []


@pytest.mark.parametrize("mutation", ["unrelated_write", "selected_approval", "foreign", "duplicate", "missing"])
def test_requested_names_intersection_preserves_full_raw_catalog_without_granting_superset(example, mutation):
    bundle, _, _, _, _, _, raw, descriptor = deepcopy(example)
    extra = LOCAL_TOOLS["ticket.close_batch"].model_dump(mode="json")
    raw["catalog"]["tools"].append(
        {
            "name": extra["name"],
            "id": extra["capability_id"],
            "tenant": bundle["scope"]["tenant_id"],
            "decision": "requires_approval",
            "risk_level": "write",
            "data_class": "internal",
            "input_schema": extra["input_schema"],
        }
    )
    if mutation == "selected_approval":
        raw["catalog"]["tools"][0]["decision"] = "requires_approval"
    elif mutation == "foreign":
        raw["catalog"]["tools"][1]["tenant"] = "foreign"
    elif mutation == "duplicate":
        raw["catalog"]["tools"].append(deepcopy(raw["catalog"]["tools"][1]))
    elif mutation == "missing":
        raw["catalog"]["tools"].pop(0)
    if mutation != "unrelated_write":
        with pytest.raises(sources.SourceError):
            candidate.tools_from_current_catalog(bundle, raw, descriptor, requested_names=["ticket.search"])
        return
    value = candidate.tools_from_current_catalog(bundle, raw, descriptor, requested_names=["ticket.search"])
    actual = tools.observe_gateway_catalog(
        raw,
        expected_scope=candidate._scope(bundle),
        local_specs=list(LOCAL_TOOLS.values()),
        quality_profile_available=True,
        requested_names=["ticket.search"],
    )
    assert sources.canonical(value) == sources.canonical(actual)
    assert [v["name"] for v in value["items"]] == ["ticket.search"]
    assert value["gateway_catalog_digest"] == sources.digest(raw)
