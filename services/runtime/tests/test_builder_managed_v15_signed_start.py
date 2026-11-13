"""V15 signed HTTP definition -> admission -> actual Runner/ToolBroker, zero native.

Real synthetic IdP JWT and packet HMAC; scripted harness decisions, explicit
synthetic Console transport. No runner/assembler/broker/asset-validator standin.
"""

import importlib.util
import json
from copy import deepcopy
from pathlib import Path

import httpx
from sqlalchemy import select
from test_builder_managed_runs_api import control, definition_body, signed, start_body
from test_builder_managed_runs_api import environment as environment

from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from runtime.api import builder_managed_runs as api
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.harness import registry
from runtime.harness.builder_managed import ManagedBuilderHarness
from runtime.loop import runner
from runtime.state import db

ORIGINAL_DRIVE = runner.drive


def test_v15_actual_signed_start_reaches_original_runner_and_toolbroker(environment, monkeypatch):
    client, _, tenant, credentials, sid, tid, unused_scripted_driver_calls = environment
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v23")
    monkeypatch.setenv("BUILDER_CONSOLE_CALLBACK_BASE_URL", "http://127.0.0.1:9123/console")
    monkeypatch.setattr(api.runner, "drive", ORIGINAL_DRIVE)
    monkeypatch.syspath_prepend(str(Path.cwd() / "services/console-api/tests"))
    spec = importlib.util.spec_from_file_location(
        "signed_start_rag_fixture", Path.cwd() / "services/console-api/tests/test_builder_rag_discovery_v3.py"
    )
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    context = fixture.observed("structured_14b_v4")
    from console_api import builder_rag_discovery_v3 as actual_wrapper

    wrapped = actual_wrapper.wrap_observation(context, generation="structured_14b_v4")
    assert Path(api.__file__).resolve() == Path.cwd() / "services/runtime/src/runtime/api/builder_managed_runs.py"
    callbacks = []
    decisions = []
    auth_checks = []
    intent = {
        "decision": "propose",
        "persona": {"kind": "set", "value": "Synthetic signed endpoint helper"},
        "execution": {"selection": "rag.neural_generation.structured_14b_v4"},
        "harness": {"kind": "keep"},
        "config": {"kind": "keep"},
        "question": None,
    }

    async def choose(body):
        observations = [row.model_dump(mode="json") for row in body.observations]
        assert len(body.trajectory) == len(observations)
        assert all(step["arguments"] == callbacks[index]["tool_call"]["arguments"] for index, step in enumerate(body.trajectory))
        decisions.append(deepcopy(observations))
        step = len(observations)
        value = {"decision": "tool_call", "question": None, "reason_code": None, "candidate_digest": None}
        if step == 0:
            value["call"] = {"name": "read_current_draft", "arguments": {}}
        elif step == 1:
            value["call"] = {"name": "discover_rag", "arguments": {"query": "source.txt", "generation": "structured_14b_v4"}}
        elif step == 2:
            value["call"] = {"name": "propose_intent", "arguments": {"intent": intent}}
        else:
            value.update(decision="finish", call=None, candidate_digest=observations[-1]["result"]["candidate_digest"])
        return value | {
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "model": "scripted-no-native",
            "evidence": {"fresh_inference": False, "native_model_called": False, "source": "signed-http-pure-test"},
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
        elif name == "discover_rag":
            result = wrapped
        else:
            assert body["compilation_evidence"] == intent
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
    assert response.json()["version"] == "managed-builder-v15"
    pins = definition.resource_pins("managed-builder-v15")
    assert set(pins) == {"planner_manifest_digest", "planner_resource_contract_digest"}
    assert all(response.json()[key] == value for key, value in pins.items())
    from runtime.execution import builder_managed_profiles

    actual = builder_managed_profiles.by_version("managed-builder-v15").decision
    config = definition.canonical_fields(tenant, "managed-builder-v15")["config"]["managed_builder"]
    assert config["tool_catalog_version"] == actual.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v12"
    assert config["tool_catalog_digest"] == actual.tool_catalog_digest()
    assert config["execution_choice_version"] == actual.CHOICE_CONTRACT_VERSION == "builder-observed-execution-choices-v5"
    assert config["execution_choice_contract_digest"] == actual.choice_contract_digest()
    assert definition.tool_definitions("managed-builder-v15") == actual.raw_tool_definitions()
    packet = start_body(environment)
    response = client.post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["state"] == "completed" and value["complete"] is True
    assert value["managed_run"]["version"] == "managed-builder-v15"
    assert value["metadata"]["planning_policy"] == "builder-managed-tool-decision-v23"
    assert all(value["metadata"][key] == expected for key, expected in pins.items())
    # Scripted decisions exercise the real Run/ToolBroker path, never native qualification.
    assert value["result"] is None
    native_pins = definition.native_protocol_pins("managed-builder-v15")
    assert all(response.json()["metadata"][key] == expected for key, expected in native_pins.items())
    assert len(decisions) == 4 and auth_checks and not unused_scripted_driver_calls
    assert [x["tool_call"]["name"] for x in callbacks] == ["read_current_draft", "discover_rag", "propose_intent"]
    assert callbacks[1]["tool_call"]["arguments"] == {"query": "source.txt", "generation": "structured_14b_v4"}

    async def actual():
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, packet["run_id"])
            stored = await session.get(db.RunInput, packet["run_id"])
            rows = (
                await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run.run_id).order_by(db.RunEventRow.seq))
            ).all()
            assert run.agent_version == "managed-builder-v15" and run.durable is False and stored is not None
            assert sum(x.type == "tool.result" for x in rows) == 3
            assert [x.payload["input"] for x in rows if x.type == "tool.requested" and x.payload.get("tool") == "discover_rag"] == [
                {"query": "source.txt", "generation": "structured_14b_v4"}
            ]

    client.portal.call(actual)
    count = len(decisions)
    repeat = client.post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert repeat.status_code == 200 and repeat.json()["replayed"] is True and len(decisions) == count
    inspection = control(environment, packet["run_id"])
    checked = client.post("/v1/builder/managed-runs/inspect", json=inspection, headers=signed(inspection, environment))
    assert checked.status_code == 200 and checked.json()["managed_run"]["version"] == "managed-builder-v15"


def test_v15_explicit_selector_does_not_extend_v9():
    import pytest

    from runtime.execution import builder_managed_profiles as profiles
    from runtime.execution import builder_tool_decision_v17 as old
    from runtime.execution import builder_tool_decision_v23 as new

    call = {"name": "discover_rag", "arguments": {"query": "source.txt", "generation": "structured_14b_v4"}}
    with pytest.raises(ValueError):
        old.check_call(call)
    assert new.check_call(call) == call
    assert profiles.by_version("managed-builder-v9").decision is old
    assert profiles.by_version("managed-builder-v15").decision is new
    assert profiles.native_call_limit("managed-builder-v15") == 8
