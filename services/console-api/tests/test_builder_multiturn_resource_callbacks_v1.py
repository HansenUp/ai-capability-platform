"""SQLite/HMAC/ASGI with actual model/RAG adapters and controlled Runtime RPC.

No inference, fixture service, real knowledge index, token or business side effect.
"""

from copy import deepcopy
from functools import partial

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.orm.attributes import flag_modified
from starlette.requests import Request
from test_builder_multiturn_tool_callbacks_v1 import owned as owned_fixture  # noqa: F401
from test_builder_rag_discovery_v3 import observed

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_native_proof as native
from console_api import builder_managed_tools as route
from console_api import builder_model_profiles, builder_rag_candidates_v3, db
from console_api import builder_multiturn_resource_callbacks_v1 as resource
from console_api import builder_multiturn_tool_callbacks_v1 as records
from console_api.builder_contracts import payload_digest
from runtime.execution import builder_staged_tool_policy_v6 as policy
from runtime.rag import generative_model


@pytest.fixture(autouse=True)
def isolated_descriptor(monkeypatch):
    # This new isolated ASGI contract test is not a production-registration test.
    # Existing candidate/callback suites retain their strict missing-pin guard.
    registered = records.PROFILE in native.PROFILES
    if not registered:
        monkeypatch.setitem(native.PROFILES, records.PROFILE, {"policy": records.POLICY, "pins": policy.native_protocol_pins()})
    else:
        assert native.PROFILES[records.PROFILE]["policy"] == records.POLICY
        assert native.PROFILES[records.PROFILE]["pins"] == policy.native_protocol_pins()
    return registered


@pytest.fixture
def owned(owned_fixture):  # noqa: F811 - pytest fixture dependency
    return owned_fixture


@pytest.fixture
def flow(c, owned, monkeypatch):
    op, bundle, _, _, old_body, _, old_change, _ = owned
    sid, tid = bundle["scope"]["session_id"], bundle["current_turn_id"]
    calls, changes = [], {"late": None, "rpc_status": 200, "ambiguous": False}

    async def identity(token, who):
        assert token == "current-user-token" and who == op  # noqa: S105 - synthetic fixture
        return "human:" + op.user

    for module in (resource, builder_model_profiles, builder_rag_candidates_v3, builder_rag_candidates_v3.profiles):
        monkeypatch.setattr(module, "_identity", identity)

    async def runtime(request):
        assert request.method == "GET" and request.headers["Authorization"] == "Bearer current-user-token"
        calls.append((request.url.path, dict(request.url.params)))
        if changes["late"]:
            await old_change(changes["late"])
        if changes["rpc_status"] != 200:
            return httpx.Response(changes["rpc_status"])
        if request.url.path == "/v1/builder/model-profiles":
            lock = generative_model.public_manifest()
            item = {
                "profile_id": "local-standalone-generation-v1",
                "model_alias": "local-qwen",
                "harness": "mock",
                "config": {
                    "data_class": "public",
                    "tools": [],
                    "local_generation": {"policy": "locked-local-chat-v1", "model_digest": lock["manifest_digest"]},
                },
            }
            return httpx.Response(
                200,
                json={
                    "protocol": "builder-model-profiles-v1",
                    "tenant_id": op.tenant,
                    "subject": "human:" + op.user,
                    "metadata": {k: lock[k] for k in ("model_id", "revision", "manifest_digest")},
                    "available": True,
                    "profiles": [item],
                },
            )
        assert request.url.path == "/v1/builder/rag/candidate-profiles-v3"
        if changes["ambiguous"]:
            return httpx.Response(409, json={"detail": {"code": "RAG_CANDIDATES_AMBIGUOUS"}})
        generation = request.url.params["generation"]
        ctx = observed(generation, "keyword")
        document = ctx["items"][0]["profile"]["document"]
        return httpx.Response(
            200,
            json={
                "protocol": "builder-rag-candidate-profiles-v1",
                "document": document,
                "items": ctx["items"],
                "unavailable": [{"mode": "neural_generation", "code": "RAG_TEMPLATE_UNAVAILABLE"}],
                "complete": False,
                "selection_is_authorization": False,
                "evidence": {
                    "scope_id": "f" * 64,
                    "tenant_id": op.tenant,
                    "subject": "human:" + op.user,
                    "checks": {},
                    "local_synthetic_only": True,
                    "executes_actions": False,
                    "context_is_authorization": False,
                },
            },
        )

    transport = httpx.MockTransport(runtime)
    monkeypatch.setattr(builder_model_profiles, "_transport", transport)
    monkeypatch.setattr(builder_rag_candidates_v3, "_transport", transport)

    async def configure(mode="chat", generation=None):
        async with db.SessionLocal() as session:
            turn = await session.get(db.BuilderConversationTurn, tid)
            value = deepcopy(turn.input)
            message = "执行模式为" + mode
            value["message"] = message
            value["planner_input"]["message"] = message
            value["managed_run"]["planner_input_digest"] = payload_digest(value["planner_input"])
            original = {k: value[k] for k in ("planning_mode", "request_id", "message", "expected_revision")}
            turn.input, turn.input_digest = value, payload_digest(original)
            flag_modified(turn, "input")
            await session.commit()
        async with db.SessionLocal() as session:
            current_bundle = await reader.read_source_bundle(session, sid, tid, op)
            turn = await session.get(db.BuilderConversationTurn, tid)
            value = deepcopy(turn.input)
            value["managed_run"]["source_bundle_digest"] = current_bundle["bundle_digest"]
            turn.input = value
            flag_modified(turn, "input")
            await session.commit()
            plan = deepcopy(value["planner_input"])
        hs = {k: v.get("const", v.get("enum", [None])[0]) for k, v in records._human_schema(current_bundle)["properties"].items()}
        ts = {k: v.get("const", v.get("enum", [None])[0]) for k, v in records._tool_schema(current_bundle)["properties"].items()}
        args = {"human_selection": hs, "tools_source_selection": ts, "execution": mode, "rag_generation": generation}
        record = policy.record_requirements(args, plan, source_bundle=current_bundle)
        return plan, args, record

    app = FastAPI()

    @app.post("/callback")
    async def callback(body: route.ToolRequest, request: Request):
        return await resource.execute_callback(sid, tid, body, request, op)

    def make(name="read_current_draft", mode="chat", generation=None):
        plan, args, record = c.portal.call(partial(configure, mode, generation))
        base = old_body()
        call_args = (
            {} if name != "discover_rag" else {"query": plan["message"], "generation": "legacy" if generation == "keyword" else generation}
        )
        return route.ToolRequest(
            run_id=base.run_id,
            call_id=base.call_id,
            definition_digest=base.definition_digest,
            tool_call={"name": name, "arguments": call_args},
            compilation_evidence=None
            if name == "read_current_draft"
            else {"protocol": records.CALLBACK_PROTOCOL, "record_arguments": args, "record_result": record},
        )

    def invoke(body, *, bad=False, actual_route=False):
        packet = tool_payload(body.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
        signature = sign_packet(packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
        headers = {"X-AI-User-Token": "current-user-token", HEADER: signature + "bad" if bad else signature}

        if actual_route:
            return c.post(
                f"/builder/sessions/{sid}/managed-tools/{tid}",
                json=body.model_dump(mode="json"),
                headers={**headers, "X-Console-User": op.user, "X-Console-Tenant": op.tenant, "X-Console-Role": op.role.name},
            )

        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as api:
                return await api.post("/callback", json=body.model_dump(mode="json"), headers=headers)

        return c.portal.call(send)

    return make, invoke, calls, changes


def test_actual_original_baseline_read_does_not_use_legacy_scope(flow):
    make, invoke, calls, _ = flow
    response = invoke(make())
    assert response.status_code == 200 and response.json()["result"] == {"baseline": None} and calls == []


def test_models_real_adapter_requires_original_standalone_record_and_current_pins(flow):
    make, invoke, calls, _ = flow
    response = invoke(make("discover_models", "standalone"))
    assert response.status_code == 200
    value = response.json()["result"]
    assert value["status"] == "verified_matches" and value["items"][0]["model_alias"] == "local-qwen"
    assert calls == [("/v1/builder/model-profiles", {})]


@pytest.mark.parametrize("generation", ["keyword", "legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
def test_rag_current_four_strategy_adapter_preserves_keyword_pair_and_source(generation, flow):
    make, invoke, calls, _ = flow
    response = invoke(make("discover_rag", "rag", generation))
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    strategy = "legacy" if generation == "keyword" else generation
    assert result["protocol"] == "managed-builder-rag-discovery-v2" and result["generation"] == strategy
    assert result["context"]["status"] == "verified_matches"
    assert calls == [("/v1/builder/rag/candidate-profiles-v3", {"generation": strategy, "query": "执行模式为rag"})]


@pytest.mark.parametrize(
    "name,mode,generation",
    [("read_current_draft", "chat", None), ("discover_models", "standalone", None), ("discover_rag", "rag", "structured_14b_v4")],
)
def test_invalid_hmac_does_not_read_any_resource(name, mode, generation, flow):
    make, invoke, calls, _ = flow
    response = invoke(make(name, mode, generation), bad=True)
    assert response.status_code == 403 and calls == []


@pytest.mark.parametrize("mutation", ["wrong_mode", "query", "generation", "record_flag", "source_pin"])
def test_source_declaration_or_record_tampering_rejected_before_read(mutation, flow):
    make, invoke, calls, changes = flow
    body = make("discover_rag", "rag", "structured_v3")
    if mutation == "wrong_mode":
        body.tool_call = {"name": "discover_models", "arguments": {}}
    elif mutation == "query":
        body.tool_call["arguments"]["query"] = "new unbound text"
    elif mutation == "generation":
        body.tool_call["arguments"]["generation"] = "structured_14b_v4"
    elif mutation == "record_flag":
        body.compilation_evidence["record_result"]["record"]["executes_actions"] = 0
    else:
        changes["late"] = "source_pin"
    response = invoke(body)
    assert response.status_code == 409 and (calls == [] if mutation != "source_pin" else len(calls) == 1)


@pytest.mark.parametrize("late", ["revision", "typed_binding", "planner_input", "history", "pending"])
def test_late_source_change_after_models_or_rag_discards_result(late, flow):
    make, invoke, calls, changes = flow
    body = make("discover_models", "standalone")
    changes["late"] = late
    response = invoke(body)
    assert response.status_code == 409 and len(calls) == 1


def test_rag_ambiguous_is_controlled_observation_not_fallback(flow):
    make, invoke, _, changes = flow
    body = make("discover_rag", "rag", "structured_v3")
    changes["ambiguous"] = True
    response = invoke(body)
    assert response.status_code == 200
    assert response.json()["result"]["context"]["status"] == "selection_required"


@pytest.mark.parametrize("status", [401, 403, 409, 503])
def test_resource_permissions_and_unknown_are_not_candidate_rejections(status, flow):
    make, invoke, _, changes = flow
    body = make("discover_models", "standalone")
    changes["rpc_status"] = status
    response = invoke(body)
    assert response.status_code == status and "candidate_rejected" not in response.text


def test_real_registered_main_route_dispatches_v22_baseline_read(flow, isolated_descriptor):
    assert isolated_descriptor, "Main-route evidence requires real production native registration"
    make, invoke, calls, _ = flow
    response = invoke(make(), actual_route=True)
    assert response.status_code == 200 and response.json()["tool_name"] == "read_current_draft"
    assert response.json()["result"] == {"baseline": None} and calls == []


def test_real_registered_main_route_does_not_fall_back_to_legacy_tool_names(flow, isolated_descriptor):
    assert isolated_descriptor, "Main-route evidence requires real production native registration"
    make, invoke, calls, _ = flow
    body = make()
    body.tool_call = {"name": "propose_intent", "arguments": {"intent": {}}}
    response = invoke(body, actual_route=True)
    assert response.status_code == 409 and calls == []
