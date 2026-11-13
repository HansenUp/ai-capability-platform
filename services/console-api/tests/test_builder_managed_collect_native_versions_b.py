"""Actual original collect POST across native22/24/25, controlled private RPC.

Console source/HMAC/audit/finalize/CAS are real; native terminal evidence is a
synthetic engineering fixture, never model qualification or a new Runtime Run.
"""

import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm.attributes import flag_modified

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload, verify_packet
from console_api import builder_conversation as conversation
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import builder_managed_tools as route
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import canonical_json, payload_digest
from runtime.execution import builder_managed_profiles as profiles


@pytest.fixture(params=["managed-builder-v22", "managed-builder-v24", "managed-builder-v25"])
def original(c, monkeypatch, request):
    version = request.param
    decision = profiles.by_version(version).decision
    # Bind the synthetic terminal to the actual current software contract, not
    # an old static evidence template which could hide a Runtime/Console drift.
    registered = native.PROFILES[version]
    assert registered["policy"] == decision.POLICY
    assert registered["catalog_version"] == decision.TOOL_CATALOG_VERSION
    assert registered["catalog_digest"] == decision.tool_catalog_digest()
    assert registered["choice_version"] == decision.CHOICE_CONTRACT_VERSION
    assert registered["choice_digest"] == decision.choice_contract_digest()
    assert registered["pins"] == decision.native_protocol_pins()
    if version == "managed-builder-v22":
        from runtime.execution import builder_multiturn_sources_v1 as human
        from runtime.execution import builder_multiturn_tool_sources_v1 as tools
    else:
        from runtime.execution import builder_multiturn_sources_v2 as human
        from runtime.execution import builder_multiturn_tool_sources_v2 as tools
    op = Operator("alice", "collect-" + uuid4().hex, Role.ADMIN)
    headers = {
        "X-Console-User": op.user,
        "X-Console-Tenant": op.tenant,
        "X-Console-Role": op.role.name,
        "X-AI-User-Token": "synthetic-collect-owner",
    }
    sid = c.post("/builder/sessions", headers=headers, json={"agent_id": "collect-target", "version": "1"}).json()["session"]["id"]
    tid, rid = uuid4().hex, "run_" + uuid4().hex
    message = "人设逐字为“Public collect helper”；执行模式为chat；工具模式为none"
    body = {"request_id": uuid4().hex, "message": message, "planning_mode": "managed-runtime-v1", "expected_revision": 0}
    plan = {"message": message, "history": [], "baseline": None, "capabilities": None}
    pins = {
        **native.PROFILES[version]["pins"],
        "planner_manifest_digest": "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
        "planner_resource_contract_digest": "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
    }
    binding = {
        "run_id": rid,
        "definition_digest": "d" * 64,
        "agent_version": version,
        "planning_policy": decision.POLICY,
        "session_revision": 1,
        "baseline_digest": payload_digest(None),
        "planner_input_digest": payload_digest(plan),
        **pins,
    }

    async def seed():
        async with db.SessionLocal() as session:
            target = await session.get(db.BuilderSession, sid)
            target.revision = 1
            source = {
                **body,
                "baseline": None,
                "planner_input": plan,
                "managed_run": deepcopy(binding),
                "source_scope": reader.source_scope_for_creation(target, None, claimed_session_revision=1),
            }
            row = db.BuilderConversationTurn(
                id=tid,
                session_id=sid,
                tenant_id=op.tenant,
                user_id=op.user,
                request_id=body["request_id"],
                state="planning",
                input=source,
                input_digest=payload_digest(body),
            )
            session.add(row)
            await session.commit()
            bundle = await reader.read_source_bundle(session, sid, tid, op)
            source = deepcopy(row.input)
            source["managed_run"]["source_bundle_digest"] = bundle["bundle_digest"]
            row.input = source
            flag_modified(row, "input")
            await session.commit()
            return bundle

    bundle = c.portal.call(seed)
    hs_schema, ts_schema = human.selection_schema(bundle), tools.selection_schema(bundle)

    def exact(schema):
        return {k: v["const"] if "const" in v else v["enum"][0] for k, v in schema["properties"].items()}

    args = {"human_selection": exact(hs_schema), "tools_source_selection": exact(ts_schema), "execution": "chat", "rag_generation": None}
    if version != "managed-builder-v22":
        args["selector_source_selection"] = exact(decision.protocol.selectors.source_selection_schema(bundle))
    record = decision.record_requirements(args, plan, source_bundle=bundle)
    observations = [
        {"tool_name": "read_current_draft", "result": {"baseline": None}},
        {"tool_name": "record_requirements", "result": record},
    ]
    if version == "managed-builder-v22":
        selection = {
            "requirements_digest": record["requirements_digest"],
            "execution_selection": "chat.default",
            "tool_selection": {"mode": "none"},
        }
    else:
        trajectory = [
            {
                "call_id": f"{i + 1:032x}",
                "tool_name": row["tool_name"],
                "arguments": a,
                "result": row["result"],
                "request_seq": i * 3 + 1,
                "result_seq": i * 3 + 3,
            }
            for i, (row, a) in enumerate(zip(observations, [{}, args], strict=True))
        ]
        value = decision.build_input(
            plan,
            observations,
            source_bundle=bundle,
            trajectory=trajectory,
            step=2,
            remaining_tokens=32768,
            remaining_seconds=1800,
            remaining_native_calls=6,
        )
        stage = decision.protocol.phase(value)
        selection = {
            "requirements_digest": record["requirements_digest"],
            "selector_choice_ref": stage["schema"]["properties"]["selector_choice_ref"]["enum"][0],
            "tool_selection": {"mode": "none"},
        }
    produced, proof = decision.compile_observed_intent({"selection": selection}, plan, observations, source_bundle=bundle)
    draft = produced.draft.model_dump(mode="json")
    envelope = {
        "protocol": "builder-human-tools-proposal-callback-v1",
        "record_arguments": args,
        "record_result": record,
        "observations": observations,
        "stage_evidence": proof,
    }

    async def identity(token, who):
        if token != "synthetic-collect-owner" or who != op:  # noqa: S105 - synthetic identity.
            raise HTTPException(403, "Synthetic current owner denied")
        return "human:alice"

    monkeypatch.setattr(conversation.catalog, "_identity", identity)
    from console_api import builder_multiturn_candidate_v1 as candidate22
    from console_api import builder_multiturn_tool_callbacks_v1 as records22
    from console_api import builder_multiturn_v24_service as base24

    monkeypatch.setattr(records22, "_identity", identity)
    monkeypatch.setattr(candidate22, "_identity", identity)
    monkeypatch.setattr(base24, "_identity", identity)
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)
    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    tool = route.ToolRequest(
        run_id=rid,
        call_id=uuid4().hex,
        definition_digest=binding["definition_digest"],
        tool_call={"name": "propose_selection", "arguments": {"selection": selection}},
        candidate=draft,
        compilation_evidence=envelope,
    )
    packet = tool_payload(tool.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
    signed = {**headers, HEADER: sign_packet(packet, tenant=op.tenant, subject="human:" + op.user, session_id=sid)}
    response = c.post(f"/builder/sessions/{sid}/managed-tools/{tid}", headers=signed, json=tool.model_dump(mode="json"))
    assert response.status_code == 200, response.text
    prior = {
        "protocol": "builder-plan-v1",
        "decision": "unavailable",
        "failure_code": "BUILDER_PLAN_UNAVAILABLE",
        "opaque": {"flag": False, "value": 1.0, "null": None},
    }

    async def unknown():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, tid)
            row.state, row.result = "unknown", deepcopy(prior)
            await session.commit()
            return deepcopy(row.input)

    original_input = c.portal.call(unknown)
    profile = native.PROFILES[version]
    evidence = {
        "scope_id": "e" * 64,
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "input_digest": payload_digest(plan),
        "definition_digest": binding["definition_digest"],
        "run_id": rid,
        "planning_policy": decision.POLICY,
        "fresh_inference": True,
        "postprocessing_repair": False,
        "executes_actions": False,
        "managed_native_calls": 4,
        "context_origin": "managed_run_tool_observations",
        "native_evidence_digests": [str(i) * 64 for i in range(1, 5)],
        "native_grammar_sampling": True,
        "sampling_format": "gbnf-v1",
        "tool_catalog_version": profile["catalog_version"],
        "tool_catalog_digest": profile["catalog_digest"],
        "tool_catalog_bound": True,
        "execution_choice_version": profile["choice_version"],
        "execution_choice_contract_digest": profile["choice_digest"],
        "execution_choice_bound": True,
        "planner_resource_bound": True,
        "native_protocol_bound": True,
        "raw_mapping_bound": True,
        "trajectory_bound": True,
        "candidate_digest": payload_digest(draft),
        **pins,
    }
    terminal = {"protocol": "builder-plan-v1", "decision": "propose", "draft": draft, "question": None, "evidence": evidence}
    calls, mode = [], {"state": "completed", "late": None}

    async def remote(request):
        payload = json.loads(request.content)
        verify_packet(request.headers[HEADER], payload, tenant=op.tenant, subject="human:" + op.user, session_id=sid)
        assert request.url.path == "/v1/builder/managed-runs/inspect"
        assert payload["run_id"] == rid and payload["session_id"] == sid and payload["turn_id"] == tid
        calls.append(request.url.path)
        if mode["late"]:
            await mode["late"]()
        return httpx.Response(
            200,
            json={
                "protocol": "managed-builder-run-response-v1",
                "run_id": rid,
                "session_id": sid,
                "turn_id": tid,
                "state": mode["state"],
                "complete": mode["state"] == "completed",
                "result": terminal if mode["state"] == "completed" else None,
                "metadata": {
                    "tenant_id": op.tenant,
                    "subject": "human:" + op.user,
                    "definition_digest": binding["definition_digest"],
                    "input_digest": payload_digest(plan),
                    "agent_version": version,
                    "planning_policy": decision.POLICY,
                    **pins,
                },
            },
        )

    monkeypatch.setattr(client, "_transport", httpx.MockTransport(remote))

    async def inspect():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, tid)
            target = await session.get(db.BuilderSession, sid)
            return {
                "state": row.state,
                "input": deepcopy(row.input),
                "result": deepcopy(row.result),
                "revision": target.revision,
                "pending": target.pending_action_id,
                "actions": await session.scalar(
                    select(func.count()).select_from(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id == sid)
                ),
                "versions": await session.scalar(
                    select(func.count()).select_from(db.AgentVersion).where(db.AgentVersion.tenant_id == op.tenant)
                ),
            }

    return c, headers, sid, tid, original_input, prior, mode, calls, inspect, draft


def test_same_original_native_completed_run_collects_to_one_confirmable_proposal_not_save(original):
    c, headers, sid, tid, source, _, _, calls, inspect, draft = original
    response = c.post(f"/builder/sessions/{sid}/conversation/{tid}/collect", headers=headers)
    assert response.status_code == 200, response.text
    value = c.portal.call(inspect)
    assert value["state"] == "completed" and value["actions"] == 1 and value["pending"] is not None and value["versions"] == 0
    assert value["result"]["draft"] == draft and canonical_json(value["input"]) == canonical_json(source)
    assert calls == ["/v1/builder/managed-runs/inspect"]
    replay = c.post(f"/builder/sessions/{sid}/conversation/{tid}/collect", headers=headers)
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert len(calls) == 1 and c.portal.call(inspect)["actions"] == 1


def test_changed_stored_native_pin_cannot_be_accepted_by_collect(original):
    c, headers, sid, tid, _, prior, _, _, inspect, _ = original

    async def change():
        async with db.SessionLocal() as session:
            row = await session.get(db.BuilderConversationTurn, tid)
            data = deepcopy(row.input)
            data["managed_run"]["native_template_sha256"] = "0" * 64
            row.input = data
            flag_modified(row, "input")
            await session.commit()

    c.portal.call(change)
    response = c.post(f"/builder/sessions/{sid}/conversation/{tid}/collect", headers=headers)
    assert response.status_code == 409, {"status": response.status_code}
    value = c.portal.call(inspect)
    assert (
        value["state"] == "unknown" and value["result"] == prior and value["actions"] == value["versions"] == 0 and value["pending"] is None
    )


def test_unknown_runtime_does_not_authorize_collect_or_new_request(original):
    c, headers, sid, tid, source, prior, mode, _, inspect, _ = original
    mode["state"] = "working"
    response = c.post(f"/builder/sessions/{sid}/conversation/{tid}/collect", headers=headers)
    assert response.status_code == 409, response.text
    value = c.portal.call(inspect)
    assert value["state"] == "unknown" and value["result"] == prior and value["input"] == source
    assert value["actions"] == value["versions"] == 0 and value["pending"] is None


@pytest.mark.parametrize("change", ["session_revision", "planner_source", "typed_input", "typed_result"])
def test_late_source_change_during_original_inspect_cannot_create_stale_proposal(original, change):
    c, headers, sid, tid, _, prior, mode, _, inspect, _ = original
    expected_result = deepcopy(prior)

    async def alter():
        async with db.SessionLocal() as session:
            if change == "session_revision":
                target = await session.get(db.BuilderSession, sid)
                target.revision += 1
            elif change == "typed_result":
                row = await session.get(db.BuilderConversationTurn, tid)
                expected_result["opaque"]["flag"] = 0
                row.result = deepcopy(expected_result)
                flag_modified(row, "result")
            else:
                row = await session.get(db.BuilderConversationTurn, tid)
                changed = deepcopy(row.input)
                if change == "typed_input":
                    changed["source_scope"]["agent_revision"] = False
                else:
                    changed["planner_input"]["message"] += " changed during inspect"
                row.input = changed
                flag_modified(row, "input")
            await session.commit()

    mode["late"] = alter
    response = c.post(f"/builder/sessions/{sid}/conversation/{tid}/collect", headers=headers)
    assert response.status_code == 409, {"status": response.status_code}
    value = c.portal.call(inspect)
    assert (
        value["state"] == "unknown"
        and canonical_json(value["result"]) == canonical_json(expected_result)
        and value["actions"] == value["versions"] == 0
        and value["pending"] is None
    )
