"""Real Runner/ToolBroker; scripted decisions and synthetic signed callback transport.

Copied bounded chain helper from B staging exercise, extended only version8 and
explicit actual strategy. Assembler/Broker/Runner/model asset verification remain
original. Zero model inference; not autonomous or real Console authority proof.
"""

import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from runtime.api.auth import Principal
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles
from runtime.harness import registry
from runtime.harness.builder_managed import ManagedBuilderHarness
from runtime.loop import runner
from runtime.run import invariant
from runtime.state import db


def _exercise(client, monkeypatch, version, scenario):
    tenant, sid, tid = uuid4().hex, uuid4().hex, uuid4().hex
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", profiles.by_version(version).policy)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", "qwen2.5-14b")
    monkeypatch.setenv("BUILDER_CONSOLE_CALLBACK_BASE_URL", "http://127.0.0.1:9123/console")
    initial = {"message": "Create a public helper.", "history": [], "baseline": None, "capabilities": None}
    messages = definition.initial_messages(tenant, sid, tid, "ADMIN", initial, version=version)
    callback_calls = []
    intent = {
        "decision": "propose",
        "persona": {"kind": "set", "value": "Public helper"},
        "execution": {"kind": "keep"},
        "harness": {"kind": "keep"},
        "config": {"kind": "keep"},
        "question": None,
    }
    bad = deepcopy(intent)
    bad["config"] = {"kind": "patch", "operations": [{"op": "remove", "path": ["missing"]}]}
    prior = deepcopy(intent)
    prior["persona"]["value"] = "Prior public helper"
    if version in {"managed-builder-v6", "managed-builder-v7", "managed-builder-v8"}:
        for value in (intent, bad, prior):
            value["execution"] = {"selection": "chat.default"}
    strategy = "structured_v3" if version == "managed-builder-v8" else "structured_v2"
    rag_context = None
    if scenario == "rag_structured":
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "rag_v7_mock_context", Path.cwd() / "services/console-api/tests/test_builder_rag_discovery_v2.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rag_context = mod.context(strategy)
        intent["execution"] = {"selection": "rag.neural_generation." + strategy}
    first = bad if scenario == "rejected_then_corrected" else prior
    decisions = []
    denied = {"value": False}

    async def choose(body):
        observed = [v.model_dump(mode="json") for v in body.observations]
        decisions.append(deepcopy(observed))
        step = len(observed)
        if scenario == "rag_structured":
            if step == 0:
                choice = {"decision": "tool_call", "call": {"name": "read_current_draft", "arguments": {}}}
            elif step == 1:
                choice = {
                    "decision": "tool_call",
                    "call": {"name": "discover_rag", "arguments": {"query": "source.txt", "generation": strategy}},
                }
            elif step == 2:
                choice = {"decision": "tool_call", "call": {"name": "propose_intent", "arguments": {"intent": intent}}}
            else:
                choice = {"decision": "finish", "call": None, "candidate_digest": observed[-1]["result"]["candidate_digest"]}
        elif scenario.startswith("budget_"):
            total_calls = {
                "budget_finish_seven": 7,
                "budget_finish_eight": 8,
                "budget_nine_blocked": 9,
                "budget_legacy_six": 6,
                "budget_legacy_seven_blocked": 7,
            }[scenario]
            if step < total_calls - 2:
                choice = {"decision": "tool_call", "call": {"name": "read_current_draft", "arguments": {}}}
            elif step == total_calls - 2:
                choice = {"decision": "tool_call", "call": {"name": "propose_intent", "arguments": {"intent": intent}}}
            else:
                choice = {"decision": "finish", "call": None, "candidate_digest": observed[-1]["result"]["candidate_digest"]}
        elif step == 0:
            choice = {"decision": "tool_call", "call": {"name": "read_current_draft", "arguments": {}}}
        elif step in {1, 2}:
            if step == 2 and scenario in {"cancel_after_decision", "revoke_after_decision"}:
                denied["value"] = True
            if step == 2:
                if scenario == "rejected_then_corrected":
                    assert observed[-1]["result"]["candidate_rejected"] is True
                    assert observed[-1]["result"]["original_intent"] == bad
                else:
                    assert observed[-1]["result"]["candidate"]["system_prompt"] == "Prior public helper"
            choice = {"decision": "tool_call", "call": {"name": "propose_intent", "arguments": {"intent": first if step == 1 else intent}}}
        else:
            last = observed[-2] if scenario == "stale_finish" else observed[-1]
            choice = {"decision": "finish", "call": None, "candidate_digest": last["result"]["candidate_digest"]}
        return {
            "question": None,
            "reason_code": None,
            "candidate_digest": None,
            **choice,
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "model": "scripted-no-native",
            "evidence": {"fresh_inference": False, "native_model_called": False, "source": "explicit-test-script"},
        }

    adapter = ManagedBuilderHarness(decide=choose)
    monkeypatch.setitem(registry._REGISTRY, definition.HARNESS, adapter)

    async def identity(agent, credential, subject):
        assert credential == "synthetic-user" and subject == "human:alice"
        return Principal(subject, tenant_id=tenant, auth_method="user", token=credential)

    monkeypatch.setattr(bridge, "current_principal", identity)

    def remote(request):
        body = json.loads(request.content)
        if "/managed-authorization/" in request.url.path:
            packet = {
                "protocol": "managed-builder-authorization-v1",
                "session_id": sid,
                "turn_id": tid,
                "operator_role": "ADMIN",
                "body": body,
            }
            verify_packet(request.headers[HEADER], packet, tenant=tenant, subject="human:alice", session_id=sid)
            if denied["value"]:
                return httpx.Response(409 if scenario == "cancel_after_decision" else 403, json={"detail": "source unavailable"})
            return httpx.Response(
                200,
                json={
                    "protocol": "managed-builder-authorization-result-v1",
                    "run_id": body["run_id"],
                    "session_id": sid,
                    "turn_id": tid,
                    "tenant_id": tenant,
                    "subject": "human:alice",
                    "definition_digest": body["definition_digest"],
                    "authorized": True,
                    "source_digest": "a" * 64,
                },
            )
        packet = tool_payload(body, session_id=sid, turn_id=tid, operator_role="ADMIN")
        verify_packet(request.headers[HEADER], packet, tenant=tenant, subject="human:alice", session_id=sid)
        callback_calls.append(body)
        name = body["tool_call"]["name"]
        if name == "read_current_draft":
            result = {"baseline": None}
        elif name == "discover_rag":
            result = {"protocol": "managed-builder-rag-discovery-v2", "generation": strategy, "context": rag_context}
        elif body["candidate_rejection"] is not None:
            result = {
                "candidate_rejected": True,
                "candidate": None,
                "reason_code": "BUILDER_INTENT_REJECTED",
                "original_intent": body["tool_call"]["arguments"]["intent"],
                "confirmable": False,
                "executes_actions": False,
            }
        else:
            result = {
                "candidate": body["candidate"],
                "candidate_digest": bridge.hashlib.sha256(definition.canonical(body["candidate"])).hexdigest(),
                "confirmable": False,
                "executes_actions": False,
            }
        value = {
            "protocol": "managed-builder-tool-observation-v1",
            "run_id": body["run_id"],
            "session_id": sid,
            "turn_id": tid,
            "tenant_id": tenant,
            "subject": "human:alice",
            "definition_digest": body["definition_digest"],
            "tool_name": name,
            "result": result,
            "result_digest": bridge.hashlib.sha256(definition.canonical(result)).hexdigest(),
        }
        return httpx.Response(200, json=value)

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(remote))

    async def execute():
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(**definition.canonical_fields(tenant, version), status="draft", rollout_percent=0, skills_lock=[])
            session.add(agent)
            await session.commit()
        rid = await runner.create_run(
            agent, "human:alice", definition.runtime_session_id(sid), rollout="managed-builder:" + tid, initial_messages=messages
        )
        async with db.SessionLocal() as session:
            session.add(db.RunInput(run_id=rid, messages=messages, fingerprint=invariant.message_hash(messages)))
            await session.commit()
        streamed = [event async for event in runner.drive(rid, agent, "human:alice", messages, credential="synthetic-user")]
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, rid)
            rows = (await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == rid).order_by(db.RunEventRow.seq))).all()
            return run.state, [(row.type, row.payload) for row in rows], streamed

    state, events, streamed = client.portal.call(execute)
    if scenario == "rag_structured":
        assert state == "completed", (state, events[-3:])
        assert len(decisions) == 4
        assert [body["tool_call"]["name"] for body in callback_calls] == ["read_current_draft", "discover_rag", "propose_intent"]
        discovery = [payload["input"] for typ, payload in events if typ == "tool.requested" and payload.get("tool") == "discover_rag"]
        assert discovery == [{"query": "source.txt", "generation": strategy}]
        candidate = callback_calls[-1]["candidate"]
        assert candidate["config"]["synthetic_rag"] == rag_context["items"][0]["profile"]["config"]["synthetic_rag"]
        assert callback_calls[-1]["compilation_evidence"]["execution"] == {"selection": "rag.neural_generation." + strategy}
        terminal = json.loads([payload for typ, payload in events if typ == "model.response"][-1]["text"])
        assert terminal["candidate_digest"] == bridge.hashlib.sha256(definition.canonical(candidate)).hexdigest()
        assert sum(typ == "tool.result" for typ, payload in events) == 3
        assert all(payload["managed_builder"]["evidence"]["fresh_inference"] is False for typ, payload in events if typ == "model.response")
        return
    if version in {"managed-builder-v6", "managed-builder-v7", "managed-builder-v8"}:
        persisted = [
            payload["input"]["intent"]["execution"]
            for typ, payload in events
            if typ == "tool.requested" and payload.get("tool") == "propose_intent"
        ]
        assert persisted and all(value == {"selection": "chat.default"} for value in persisted)
    if scenario.startswith("budget_"):
        count = {
            "budget_finish_seven": 7,
            "budget_finish_eight": 8,
            "budget_nine_blocked": 8,
            "budget_legacy_six": 6,
            "budget_legacy_seven_blocked": 6,
        }[scenario]
        completed = scenario not in {"budget_nine_blocked", "budget_legacy_seven_blocked"}
        assert state == ("completed" if completed else "failed")
        assert len(decisions) == count  # No ninth/V6 or seventh/legacy native dispatch.
        terminals = [
            json.loads(payload["text"])
            for typ, payload in events
            if typ == "model.response" and "managed-builder-terminal-v1" in payload.get("text", "")
        ]
        assert len(terminals) == (1 if completed else 0)
        if completed:
            assert (
                terminals[0]["candidate_digest"] == bridge.hashlib.sha256(definition.canonical(callback_calls[-1]["candidate"])).hexdigest()
            )
        assert "synthetic-user" not in json.dumps(events)
        return
    if scenario in {"cancel_after_decision", "revoke_after_decision"}:
        assert state == "failed"
        assert len(decisions) == 3 and len(callback_calls) == 2
        assert callback_calls[0]["tool_call"]["name"] == "read_current_draft"
        assert callback_calls[1]["candidate"]["system_prompt"] == "Prior public helper"
        assert sum(typ == "tool.requested" for typ, _ in events) == 2
        assert sum(typ == "model.response" for typ, _ in events) == 2
        assert not any(typ == "model.response" and "managed-builder-terminal-v1" in payload.get("text", "") for typ, payload in events)
        return
    if scenario == "stale_finish":
        assert state == "failed"
        assert len(decisions) == 4 and len(callback_calls) == 3
        assert sum(typ == "tool.result" for typ, _ in events) == 3
        assert not any(typ == "model.response" and "managed-builder-terminal-v1" in payload.get("text", "") for typ, payload in events)
        return
    assert state == "completed", (state, events[-3:])
    assert len(decisions) == 4 and len(callback_calls) == 3
    assert [body["tool_call"]["name"] for body in callback_calls] == ["read_current_draft", "propose_intent", "propose_intent"]
    if scenario == "rejected_then_corrected":
        assert callback_calls[1]["candidate"] is None and callback_calls[1]["candidate_rejection"] == "BUILDER_INTENT_REJECTED"
    else:
        assert callback_calls[1]["candidate"]["system_prompt"] == "Prior public helper"
        assert callback_calls[1]["candidate"] != callback_calls[2]["candidate"]
    assert callback_calls[2]["candidate"]["system_prompt"] == "Public helper"
    if version in {"managed-builder-v6", "managed-builder-v7", "managed-builder-v8"}:
        assert all(
            body["tool_call"]["arguments"]["intent"]["execution"] == {"selection": "chat.default"}
            for body in callback_calls
            if body["tool_call"]["name"] == "propose_intent"
        )
    for kind in ("tool.requested", "tool.decision", "tool.executing", "tool.executed", "tool.result"):
        assert sum(typ == kind for typ, _ in events) == 3
    assert sum(typ == "model.response" for typ, _ in events) == 4
    assert "synthetic-user" not in json.dumps(events)
    requests = [payload for typ, payload in events if typ == "model.request"]
    assert all(payload["model_version"]["status"] == "managed_local_locked" for payload in requests)
    assert all(payload["model_version"]["pin"] is None for payload in requests)
    assert all(payload["managed_builder"]["evidence"]["fresh_inference"] is False for typ, payload in events if typ == "model.response")
    assert any(getattr(event, "stop_reason", None) == "end_turn" for event in streamed)
    terminal = json.loads([payload for typ, payload in events if typ == "model.response"][-1]["text"])
    assert terminal["candidate_digest"] == bridge.hashlib.sha256(definition.canonical(callback_calls[2]["candidate"])).hexdigest()


@pytest.mark.parametrize(
    "version,scenario",
    [
        ("managed-builder-v8", "rag_structured"),
        ("managed-builder-v7", "rag_structured"),
        ("managed-builder-v8", "rejected_then_corrected"),
        ("managed-builder-v8", "two_valid"),
        ("managed-builder-v8", "stale_finish"),
        ("managed-builder-v8", "cancel_after_decision"),
        ("managed-builder-v8", "revoke_after_decision"),
        ("managed-builder-v8", "budget_finish_eight"),
        ("managed-builder-v8", "budget_nine_blocked"),
    ],
)
def test_actual_runner_toolbroker_versioned_scripted_paths(client, monkeypatch, version, scenario):
    _exercise(client, monkeypatch, version, scenario)


def test_v7_refuses_v3_raw_selector_and_v8_definition_binds_actual_guide(monkeypatch):
    monkeypatch.setenv("BUILDER_MANAGED_MAX_WALL_SECONDS", "1800")
    call = {"name": "discover_rag", "arguments": {"query": "source.txt", "generation": "structured_v3"}}
    with pytest.raises(ValueError):
        profiles.by_version("managed-builder-v7").decision.check_call(call)
    actual = profiles.by_version("managed-builder-v8").decision
    assert actual.check_call(call) == call
    config = definition.canonical_fields("default", "managed-builder-v8")["config"]["managed_builder"]
    assert config["tool_catalog_version"] == actual.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v4"
    assert config["tool_catalog_digest"] == actual.tool_catalog_digest()
    assert config["execution_choice_version"] == actual.CHOICE_CONTRACT_VERSION == "builder-observed-execution-choices-v3"
    assert config["execution_choice_contract_digest"] == actual.choice_contract_digest()
    assert config["max_native_calls"] == 8
