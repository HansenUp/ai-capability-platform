"""Real signed admission/Runner/Broker; scripted native bytes, synthetic Console.

No model inference. Actual shared profile/bridge hooks must be installed; this
suite deliberately does not monkeypatch version mappings or source validation.
"""

import json
from copy import deepcopy
from uuid import uuid4

import httpx
from sqlalchemy import select
from test_builder_managed_runs_api import definition_body, signed, start_body
from test_builder_managed_runs_api import environment as environment

from ai_contract import builder_human_sources_v1 as source
from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from runtime.api import builder_managed_runs as api
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_multiturn_sources_v2 as human
from runtime.execution import builder_multiturn_tool_sources_v2 as human_tools
from runtime.execution import builder_staged_tool_policy_v9 as policy
from runtime.execution import builder_staged_tool_protocol_v9 as protocol
from runtime.harness import registry
from runtime.harness.builder_managed import ManagedBuilderHarness
from runtime.loop import runner
from runtime.state import db

ORIGINAL_DRIVE = runner.drive


def test_v25_real_clarify_then_new_human_field_sources_and_second_runner(environment, monkeypatch):
    invalid = None
    client, _, tenant, credentials, sid, tid, old_drive_calls = environment
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", policy.POLICY)
    monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
    monkeypatch.setenv("BUILDER_CONSOLE_CALLBACK_BASE_URL", "http://127.0.0.1:9123/console")
    monkeypatch.setattr(api.runner, "drive", ORIGINAL_DRIVE)
    persona = "公开合成工单只读助手。"
    message = "请先询问执行方式和业务工具。人设逐字为“" + persona + '”；config.x_public={"enabled":false,"n":1,"ratio":1.0,"empty":null}'
    original = {"message": message, "history": [], "baseline": None, "capabilities": None}
    scope = {
        "tenant_id": tenant,
        "user_id": "alice",
        "session_id": sid,
        "agent_id": "new-target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": source.digest(None),
    }
    turn = {
        "turn_id": tid,
        "request_id": "synthetic-original-human-request",
        "tenant_id": tenant,
        "user_id": "alice",
        "session_id": sid,
        "agent_id": "new-target",
        "version": "1",
        "session_revision": 1,
        "state": "planning",
        "message": message,
        "turn_input_digest": source.digest(original),
        "assistant_result": None,
    }
    bundle = source.build_bundle(scope, [turn], current_turn_id=tid, pending_action_id=None)
    hc = human.field_catalog(bundle)
    hs = {"protocol": human.PROTOCOL, "bundle_digest": hc["bundle_digest"], "catalog_digest": hc["catalog_digest"]}
    for field, value in hc["fields"].items():
        hs[field + "_ref"] = value["items"][0]["field_ref"] if value["status"] == "unique" else None
    tc = human_tools.tool_field_catalog(bundle)
    ts = {
        "protocol": human_tools.PROTOCOL,
        "bundle_digest": tc["bundle_digest"],
        "catalog_digest": tc["catalog_digest"],
        "tools_ref": tc["items"][0]["field_ref"] if tc["items"] else None,
    }
    selector_schema = protocol.selectors.source_selection_schema(bundle)
    selector_source = {key: value["const"] for key, value in selector_schema["properties"].items()}
    record_args = {
        "selector_source_selection": selector_source,
        "human_selection": hs,
        "tools_source_selection": ts,
        "execution": "chat",
        "rag_generation": None,
    }
    callbacks, decisions = [], []
    phase = "first"
    question = "请选择执行方式和业务工具。助手示例‘工具模式为none’只是说明。"

    async def choose(body):
        assert source.canonical(body.source_bundle) == source.canonical(bundle)
        assert len(body.trajectory) == len(body.observations)
        index = len(body.observations)
        decisions.append(index)
        if phase == "first" and index == 1:
            call = {"name": "request_clarification", "arguments": {"question": question, "reason_code": "NECESSARY_INPUT_OR_COMPATIBILITY"}}
        elif index == 0:
            call = {"name": "read_current_draft", "arguments": {}}
        elif index == 1:
            args = deepcopy(record_args)
            if invalid == "source_ref":
                args["human_selection"]["persona_ref"] = "f" * 16
            call = {"name": "record_requirements", "arguments": args}
        elif index == 2 and invalid != "skip_discovery":
            call = {"name": "discover_tools", "arguments": {"query": "ticket.search"}}
        elif index in {2, 3}:
            if invalid == "skip_discovery":
                selection = {"requirements_digest": "a" * 64, "selector_choice_ref": "f" * 16, "tool_selection": {"mode": "none"}}
            else:
                stage = protocol.phase(body)["schema"]["properties"]
                tool = body.observations[-1]["result"]
                selection = {
                    "requirements_digest": stage["requirements_digest"]["const"],
                    "selector_choice_ref": stage["selector_choice_ref"]["enum"][0],
                    "tool_selection": {
                        "mode": "selected",
                        "profile_ref": tool["profile_ref"],
                        "references": [tool["items"][0]["reference"]],
                    },
                }
            call = {"name": "propose_selection", "arguments": {"selection": selection}}
        else:
            call = {"name": "finish_proposal", "arguments": {"candidate_digest": body.observations[-1]["result"]["candidate_digest"]}}
        decision, _ = protocol.parse_native("<tool_call>" + json.dumps(call) + "</tool_call>", body)
        return {
            **decision,
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "model": "scripted-no-model",
            "evidence": {"fresh_inference": False, "native_model_called": False, "source": "v25-synthetic-signed-runner"},
        }

    monkeypatch.setitem(registry._REGISTRY, definition.HARNESS, ManagedBuilderHarness(decide=choose))

    def remote(request):
        value = json.loads(request.content)
        if "/managed-authorization/" in request.url.path:
            packet = {
                "protocol": "managed-builder-authorization-v1",
                "session_id": sid,
                "turn_id": tid,
                "operator_role": "ADMIN",
                "body": value,
            }
            verify_packet(request.headers[HEADER], packet, tenant=tenant, subject="human:alice", session_id=sid)
            return httpx.Response(
                200,
                json={
                    "protocol": "managed-builder-authorization-result-v1",
                    **value,
                    "session_id": sid,
                    "turn_id": tid,
                    "tenant_id": tenant,
                    "subject": "human:alice",
                    "authorized": True,
                    "source_digest": source.digest(bundle),
                },
            )
        verify_packet(
            request.headers[HEADER],
            tool_payload(value, session_id=sid, turn_id=tid, operator_role="ADMIN"),
            tenant=tenant,
            subject="human:alice",
            session_id=sid,
        )
        callbacks.append(value)
        name = value["tool_call"]["name"]
        if name == "read_current_draft":
            result = {"baseline": None}
        elif name == "record_requirements":
            result = value["compilation_evidence"]["record_result"]
            assert result == policy.record_requirements(record_args, original, source_bundle=bundle)
        elif name == "discover_tools":
            spec = LOCAL_TOOLS["ticket.search"]
            assert spec.data_class == "internal"
            item = {
                "id": spec.capability_id,
                "name": spec.name,
                "description": spec.description,
                "tenant": tenant,
                "system": "synthetic",
                "decision": "allow",
                "input_schema": spec.input_schema,
                "risk_level": "read",
                "data_class": "public",
                "supports_dry_run": spec.supports_dry_run,
                "requires_idempotency_key": False,
            }
            result = {
                "protocol": "builder-session-capabilities-v1",
                "session_id": sid,
                "tenant_id": tenant,
                "user_id": "alice",
                "agent_id": "new-target",
                "version": "1",
                "category": "tools",
                "status": "verified_current_catalog",
                "selection_is_authorization": False,
                "complete": False,
                "catalog": {
                    "tenant_id": tenant,
                    "subject": "human:alice",
                    "agent_id": "new-target",
                    "version": "1",
                    "source": "gateway_policy_search",
                    "config_digest": source.digest(None),
                    "query": "ticket.search",
                    "limit": 5,
                    "degraded": False,
                    "complete": False,
                    "snapshot_guaranteed": False,
                    "selection_status": "catalog",
                    "tools": [item],
                },
            }
        else:
            assert name == "propose_selection"
            draft = value["candidate"]
            assert draft["system_prompt"] == persona and draft["config"]["tools"] == ["ticket.search"]
            assert draft["config"]["x_public"] == {"enabled": False, "n": 1, "ratio": 1.0, "empty": None}
            assert type(draft["config"]["x_public"]["ratio"]) is float
            result = {"candidate": draft, "candidate_digest": source.digest(draft), "confirmable": False, "executes_actions": False}
        return httpx.Response(
            200,
            json={
                "protocol": "managed-builder-tool-observation-v1",
                "run_id": value["run_id"],
                "session_id": sid,
                "turn_id": tid,
                "tenant_id": tenant,
                "subject": "human:alice",
                "definition_digest": value["definition_digest"],
                "tool_name": name,
                "result": result,
                "result_digest": source.digest(result),
            },
        )

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(remote))
    first_packet = start_body(environment)
    first_packet["binding"]["plan_input"] = deepcopy(original)
    first_packet["binding"]["source_bundle"] = deepcopy(bundle)
    first_response = client.post("/v1/builder/managed-runs", json=first_packet, headers=signed(first_packet, environment))
    assert first_response.status_code == 200, first_response.text
    assert first_response.json()["state"] == "completed" and first_response.json()["result"] is None
    assert decisions == [0, 1]
    assert [value["tool_call"]["name"] for value in callbacks] == ["read_current_draft"]

    async def first_terminal_from_real_run():
        async with db.SessionLocal() as session:
            first_run = await session.get(db.Run, first_packet["run_id"])
            assert first_run.state == "completed"
            rows = (
                await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == first_run.run_id).order_by(db.RunEventRow.seq))
            ).all()
            terminals = [json.loads(row.payload["text"]) for row in rows if row.type == "model.response" and row.payload.get("text")]
            assert len(terminals) == 1 and terminals[0]["decision"] == "clarify"
            assert terminals[0]["question"] == question
            assert len([row for row in rows if row.type == "model.request"]) == 2
            return terminals[0]

    terminal = client.portal.call(first_terminal_from_real_run)
    previous = {**deepcopy(turn), "state": "completed", "assistant_result": deepcopy(terminal)}
    first_message = message
    tid = uuid4().hex
    message = '执行模式为chat；工具模式为 selected ["ticket.search"]'
    original = {
        "message": message,
        "history": [{"role": "user", "content": first_message}, {"role": "assistant", "content": terminal["question"]}],
        "baseline": None,
        "capabilities": None,
    }
    scope = {**scope, "session_revision": 2}
    turn = {
        **turn,
        "turn_id": tid,
        "request_id": "new-explicit-human-reply",
        "session_revision": 2,
        "message": message,
        "turn_input_digest": source.digest(original),
    }
    bundle = source.build_bundle(scope, [previous, turn], current_turn_id=tid, pending_action_id=None)
    assert bundle["turns"][0]["assistant_result"] == terminal
    hc = human.field_catalog(bundle)
    hs = {"protocol": human.PROTOCOL, "bundle_digest": hc["bundle_digest"], "catalog_digest": hc["catalog_digest"]}
    for field, value in hc["fields"].items():
        hs[field + "_ref"] = value["items"][0]["field_ref"] if value["status"] == "unique" else None
    assert hc["fields"]["persona"]["items"][0]["turn_id"] == previous["turn_id"]
    assert hc["fields"]["config"]["items"][0]["turn_id"] == previous["turn_id"]
    assert hc["fields"]["execution"]["items"][0]["turn_id"] == tid
    tc = human_tools.tool_field_catalog(bundle)
    assert tc["items"][0]["turn_id"] == tid
    ts = {
        "protocol": human_tools.PROTOCOL,
        "bundle_digest": tc["bundle_digest"],
        "catalog_digest": tc["catalog_digest"],
        "tools_ref": tc["items"][0]["field_ref"],
    }
    selector_schema = protocol.selectors.source_selection_schema(bundle)
    selector_source = {key: value["const"] for key, value in selector_schema["properties"].items()}
    record_args = {
        "human_selection": hs,
        "tools_source_selection": ts,
        "selector_source_selection": selector_source,
        "execution": "chat",
        "rag_generation": None,
    }
    callbacks.clear()
    decisions.clear()
    phase = "second"
    descriptor = definition_body(environment)
    response = client.post("/v1/builder/managed-definition", json=descriptor, headers=signed(descriptor, environment))
    assert response.status_code == 200, response.text
    assert response.json()["version"] == "managed-builder-v25"
    packet = start_body(environment)
    packet["binding"]["plan_input"] = original
    packet["binding"]["source_bundle"] = bundle
    packet["binding"]["turn_id"] = tid
    assert packet["run_id"] != first_packet["run_id"]
    response = client.post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert response.status_code == 200, response.text
    result = response.json()
    expected = (
        ["read_current_draft", "record_requirements", "discover_tools", "propose_selection"]
        if invalid is None
        else ["read_current_draft"]
        if invalid == "source_ref"
        else ["read_current_draft", "record_requirements"]
    )
    assert [v["tool_call"]["name"] for v in callbacks] == expected, result
    assert len(decisions) == (5 if invalid is None else 2 if invalid == "source_ref" else 3)
    assert not old_drive_calls
    assert result["state"] == ("completed" if invalid is None else "failed"), result
    assert result["result"] is None  # Scripted output cannot claim fresh native admission.

    async def persisted():
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, packet["run_id"])
            stored = await session.get(db.RunInput, run.run_id)
            assert run.agent_version == "managed-builder-v25" and run.durable is False
            assert json.loads(stored.messages[0]["content"])["source_bundle"] == bundle
            rows = (
                await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run.run_id).order_by(db.RunEventRow.seq))
            ).all()
            assert [r.payload["tool"] for r in rows if r.type == "tool.requested"] == expected
            assert len([r for r in rows if r.type == "model.request"]) == len(decisions)

    client.portal.call(persisted)
