"""V21 staged V5 signed HTTP definition -> admission -> actual Runner/ToolBroker, zero native.

Real synthetic IdP JWT and packet HMAC; scripted harness decisions, explicit
synthetic Console transport. No runner/assembler/broker/asset-validator standin.
"""

import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from test_builder_managed_runs_api import control, definition_body, signed, start_body
from test_builder_managed_runs_api import environment as environment

from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from runtime.api import builder_managed_runs as api
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_staged_intent_v4 as staged
from runtime.harness import registry
from runtime.harness.builder_managed import ManagedBuilderHarness
from runtime.loop import runner
from runtime.state import db

ORIGINAL_DRIVE = runner.drive


@pytest.mark.parametrize("invalid_field", ["none", "initial_refuse", "candidate_refuse"])
def test_v21_scripted_stages_and_phase_rejection(environment, monkeypatch, invalid_field):
    client, _, tenant, credentials, sid, tid, unused_scripted_driver_calls = environment
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-staged-decision-v5")
    monkeypatch.setenv("BUILDER_CONSOLE_CALLBACK_BASE_URL", "http://127.0.0.1:9123/console")
    monkeypatch.setattr(api.runner, "drive", ORIGINAL_DRIVE)
    from test_builder_patch_profiles import model_context

    wrapped = model_context()["models"]
    assert Path(api.__file__).resolve() == Path.cwd() / "services/runtime/src/runtime/api/builder_managed_runs.py"

    async def existing_agents():
        async with db.SessionLocal() as session:
            return {(row.agent_id, row.version) for row in (await session.scalars(select(db.AgentVersion))).all()}

    preexisting_agents = client.portal.call(existing_agents)
    callbacks = []
    decisions = []
    auth_checks = []
    # Public engineering values, never C's independent qualification inputs.
    persona = "你是通用合成资料核对助手。"
    extension = '{"enabled":false,"revision":7,"weight":1.0,"reserved":null,"items":[1,"公开"]}'
    message = (
        "明确选择当前已验证的本地独立生成模板，人设必须为“"
        + persona
        + "”，config.x_engineering="
        + extension
        + "，不保存、不执行、不审批、不发布，仅供人类确认。"
    )
    script_input = {"message": message, "history": [], "baseline": None, "capabilities": None}

    def native_requirements():
        literals = staged.literal_catalog(script_input)
        return {
            "protocol": "builder-staged-native-requirements-v4",
            "execution": "chat" if invalid_field == "mode" else "standalone",
            "rag_generation": None,
            "persona_ref": next(v["literal_ref"] for v in literals if v["text"] == persona),
            "config_merge_ref": None if invalid_field == "config" else next(v["literal_ref"] for v in literals if v["text"] == extension),
        }

    async def choose(body):
        observations = deepcopy(body.observations)
        assert all(type(row) is dict for row in observations)
        assert len(body.trajectory) == len(observations)
        for index, pair in enumerate(body.trajectory):
            assert pair["arguments"] == callbacks[index]["tool_call"]["arguments"]
            assert pair["result"] == observations[index]["result"]
        decisions.append(deepcopy(observations))
        step = len(observations)
        value = {"decision": "tool_call", "question": None, "reason_code": None, "candidate_digest": None}
        if step == 0:
            value["call"] = {"name": "read_current_draft", "arguments": {}}
        elif step == 1:
            value["call"] = {"name": "record_requirements", "arguments": {"requirements": native_requirements()}}
            from jsonschema import Draft202012Validator

            from runtime.execution import builder_staged_tool_policy_v5 as current_policy

            assert Draft202012Validator(current_policy.validation_schema(body)).is_valid(value["call"]) is True
        elif step == 2:
            value["call"] = {"name": "discover_models", "arguments": {}}
        elif step == 3:
            requirements = staged.requirements_from_observations(script_input, observations)
            catalog = staged.reference_catalog(requirements, script_input, staged.resource_observations(observations))
            selection = {
                "protocol": "builder-staged-selection-v1",
                "requirements_digest": catalog["requirements_digest"],
                "catalog_digest": catalog["catalog_digest"],
                "reference": catalog["items"][0]["reference"],
            }
            value["call"] = {"name": "propose_selection", "arguments": {"selection": selection}}
        else:
            value.update(decision="finish", call=None, candidate_digest=observations[-1]["result"]["candidate_digest"])
        from runtime.execution import builder_staged_tool_protocol_v5 as current_protocol

        if (invalid_field == "initial_refuse" and step == 0) or (invalid_field == "candidate_refuse" and step == 4):
            function = {"name": "refuse_request", "arguments": {"reason_code": "UNSUPPORTED_SENSITIVE_ACTION"}}
        elif value["decision"] == "finish":
            function = {"name": "finish_proposal", "arguments": {"candidate_digest": value["candidate_digest"]}}
        else:
            function = value["call"]
        # Scripted bytes still pass the actual versioned strict native parser.
        # No source/context decision or sampling constraint is bypassed here.
        value = current_protocol.parse_native("<tool_call>" + json.dumps(function) + "</tool_call>", body)[0]
        return value | {
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "model": "scripted-no-native",
            "evidence": {"fresh_inference": False, "native_model_called": False, "source": "signed-http-engineering-test"},
        }

    monkeypatch.setitem(registry._REGISTRY, definition.HARNESS, ManagedBuilderHarness(decide=choose))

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
            auth_checks.append(body)
            return httpx.Response(
                200,
                json={
                    "protocol": "managed-builder-authorization-result-v1",
                    **body,
                    "session_id": sid,
                    "turn_id": tid,
                    "tenant_id": tenant,
                    "subject": "human:alice",
                    "authorized": True,
                    "source_digest": "a" * 64,
                },
            )
        verify_packet(
            request.headers[HEADER],
            tool_payload(body, session_id=sid, turn_id=tid, operator_role="ADMIN"),
            tenant=tenant,
            subject="human:alice",
            session_id=sid,
        )
        callbacks.append(body)
        name = body["tool_call"]["name"]
        if name == "read_current_draft":
            result = {"baseline": None}
        elif name == "record_requirements":
            result = body["compilation_evidence"]["record_result"]
            assert result == staged.record_requirements(native_requirements(), script_input)
        elif name == "discover_models":
            result = wrapped
        else:
            assert name == "propose_selection"
            assert body["compilation_evidence"]["protocol"] == "builder-staged-callback-v1"
            assert body["candidate"]["system_prompt"] == persona
            assert body["candidate"]["config"]["x_engineering"] == json.loads(extension)
            result = {
                "candidate": body["candidate"],
                "candidate_digest": api._sha(body["candidate"]),
                "confirmable": False,
                "executes_actions": False,
            }
        return httpx.Response(
            200,
            json={
                "protocol": "managed-builder-tool-observation-v1",
                "run_id": body["run_id"],
                "session_id": sid,
                "turn_id": tid,
                "tenant_id": tenant,
                "subject": "human:alice",
                "definition_digest": body["definition_digest"],
                "tool_name": name,
                "result": result,
                "result_digest": api._sha(result),
            },
        )

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(remote))
    descriptor = definition_body(environment)
    response = client.post("/v1/builder/managed-definition", json=descriptor, headers=signed(descriptor, environment))
    assert response.status_code == 200, response.text
    assert response.json()["version"] == "managed-builder-v21"
    pins = definition.resource_pins("managed-builder-v21")
    assert set(pins) == {"planner_manifest_digest", "planner_resource_contract_digest"}
    assert all(response.json()[key] == value for key, value in pins.items())
    from runtime.execution import builder_managed_profiles

    actual = builder_managed_profiles.by_version("managed-builder-v21").decision
    config = definition.canonical_fields(tenant, "managed-builder-v21")["config"]["managed_builder"]
    assert config["tool_catalog_version"] == actual.TOOL_CATALOG_VERSION == "builder-staged-tool-catalog-v5"
    assert config["tool_catalog_digest"] == actual.tool_catalog_digest()
    assert config["execution_choice_version"] == actual.CHOICE_CONTRACT_VERSION == "builder-staged-reference-choices-v5"
    assert config["execution_choice_contract_digest"] == actual.choice_contract_digest()
    assert definition.tool_definitions("managed-builder-v21") == actual.raw_tool_definitions()
    packet = start_body(environment)
    packet["binding"]["plan_input"] = script_input
    response = client.post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert response.status_code == 200, response.text
    value = response.json()
    if invalid_field != "none":
        assert value["state"] == "failed", value
        assert value.get("result") is None
        assert len(decisions) == (1 if invalid_field == "initial_refuse" else 5)
        expected_calls = (
            []
            if invalid_field == "initial_refuse"
            else ["read_current_draft", "record_requirements", "discover_models", "propose_selection"]
        )
        assert [x["tool_call"]["name"] for x in callbacks] == expected_calls

        async def invalid_events():
            async with db.SessionLocal() as session:
                rows = (
                    await session.scalars(
                        select(db.RunEventRow).where(db.RunEventRow.run_id == packet["run_id"]).order_by(db.RunEventRow.seq)
                    )
                ).all()
                assert [r.payload["tool"] for r in rows if r.type == "tool.requested"] == expected_calls
                assert (await session.get(db.Run, packet["run_id"])).state == "failed"

        client.portal.call(invalid_events)
        return
    if value["state"] != "completed":

        async def failure_events():
            async with db.SessionLocal() as session:
                rows = (
                    await session.scalars(
                        select(db.RunEventRow).where(db.RunEventRow.run_id == packet["run_id"]).order_by(db.RunEventRow.seq)
                    )
                ).all()
                return [(row.type, row.payload) for row in rows if row.type in {"run.error", "tool.result", "run.state"}]

        raise AssertionError((value, client.portal.call(failure_events), [item["tool_call"]["name"] for item in callbacks], len(decisions)))
    assert value["complete"] is True
    assert value["managed_run"]["version"] == "managed-builder-v21"
    assert value["metadata"]["planning_policy"] == "builder-managed-staged-decision-v5"
    assert all(value["metadata"][key] == expected for key, expected in pins.items())
    # Scripted decisions exercise the real Run/ToolBroker path, never native qualification.
    assert value["result"] is None
    native_pins = definition.native_protocol_pins("managed-builder-v21")
    assert all(response.json()["metadata"][key] == expected for key, expected in native_pins.items())
    assert len(decisions) == 5 and auth_checks and not unused_scripted_driver_calls
    assert [x["tool_call"]["name"] for x in callbacks] == [
        "read_current_draft",
        "record_requirements",
        "discover_models",
        "propose_selection",
    ]
    assert callbacks[2]["tool_call"]["arguments"] == {}

    async def actual():
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, packet["run_id"])
            stored = await session.get(db.RunInput, packet["run_id"])
            rows = (
                await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run.run_id).order_by(db.RunEventRow.seq))
            ).all()
            assert run.agent_version == "managed-builder-v21" and run.durable is False and stored is not None
            assert sum(x.type == "tool.result" for x in rows) == 4
            requested = [x for x in rows if x.type == "tool.requested"]
            results = [x for x in rows if x.type == "tool.result"]
            assert [x.payload["tool"] for x in requested] == [
                "read_current_draft",
                "record_requirements",
                "discover_models",
                "propose_selection",
            ]
            assert [x.seq for x in rows] == sorted({x.seq for x in rows})
            assert len(decisions) == 5
            assert "synthetic-user" not in json.dumps([x.payload for x in rows])
            assert len(results) == len(requested)
            assert len({row.payload["call_id"] for row in requested}) == 4
            for request_row, result_row, callback in zip(requested, results, callbacks, strict=True):
                assert request_row.payload["call_id"] == result_row.payload["call_id"] == callback["call_id"]
                assert request_row.seq < result_row.seq
            terminal = json.loads([row.payload["text"] for row in rows if row.type == "model.response"][-1])
            assert terminal["candidate_digest"] == api._sha(callbacks[-1]["candidate"])
            assert terminal["executes_actions"] is False
            agents = (await session.scalars(select(db.AgentVersion))).all()
            assert {(row.agent_id, row.version) for row in agents} - preexisting_agents == {
                (definition.derive_id(tenant), "managed-builder-v21")
            }

            assert [x.payload["input"] for x in rows if x.type == "tool.requested" and x.payload.get("tool") == "discover_models"] == [{}]

    client.portal.call(actual)
    count = len(decisions)
    repeat = client.post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert repeat.status_code == 200 and repeat.json()["replayed"] is True and len(decisions) == count
    inspection = control(environment, packet["run_id"])
    checked = client.post("/v1/builder/managed-runs/inspect", json=inspection, headers=signed(inspection, environment))
    assert checked.status_code == 200 and checked.json()["managed_run"]["version"] == "managed-builder-v21"
