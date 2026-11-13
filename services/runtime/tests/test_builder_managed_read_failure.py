"""Real Runner/Broker managed READ failures, signed synthetic callback, zero native."""

import json
from copy import deepcopy

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_builder_managed_runs_api import definition_body, signed, start_body
from test_builder_managed_runs_api import environment as environment
from test_builder_managed_v17_scripted_runner_c import ORIGINAL_DRIVE

from ai_contract.builder_managed_transport import HEADER, tool_payload, verify_packet
from runtime.api import builder_managed_runs as api
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.harness import registry
from runtime.harness.builder_managed import ManagedBuilderHarness
from runtime.state import db


@pytest.mark.parametrize("fault", ["crossfield", "forbidden", "value_error"])
def test_managed_read_contract_or_service_error_finishes_same_run_once(environment, monkeypatch, fault):
    client, _, tenant, _, sid, tid, unused_driver = environment
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-staged-decision-v1")
    monkeypatch.setenv("BUILDER_CONSOLE_CALLBACK_BASE_URL", "http://127.0.0.1:9123/console")
    monkeypatch.setattr(api.runner, "drive", ORIGINAL_DRIVE)
    decisions, callbacks = [], []
    original_input = {"message": "public engineering standalone request", "history": [], "baseline": None, "capabilities": None}

    async def choose(body):
        decisions.append(deepcopy(body.observations))
        assert len(decisions) <= 2, "a failed tool must not cause another model decision"
        if not body.observations:
            call = {"name": "read_current_draft", "arguments": {}}
        else:
            call = {
                "name": "record_requirements",
                "arguments": {
                    "requirements": {
                        "protocol": "builder-staged-native-requirements-v1",
                        "execution": "standalone",
                        "rag_generation": "structured_v2" if fault == "crossfield" else None,
                        "persona_ref": None,
                        "config_merge_ref": None,
                    }
                },
            }
        return {
            "decision": "tool_call",
            "call": call,
            "question": None,
            "reason_code": None,
            "candidate_digest": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "model": "scripted-no-native",
            "evidence": {"fresh_inference": False, "native_model_called": False},
        }

    monkeypatch.setitem(registry._REGISTRY, definition.HARNESS, ManagedBuilderHarness(decide=choose))
    original_execute = bridge.execute

    async def execute(rc, tool, tool_input, call_id):
        if tool.name == "record_requirements" and fault != "crossfield":
            if fault == "forbidden":
                raise HTTPException(403, "synthetic revoked source; do not expose exception text")
            raise ValueError("synthetic private contract detail; not public evidence")
        return await original_execute(rc, tool, tool_input, call_id)

    monkeypatch.setattr(bridge, "execute", execute)

    def remote(request):
        body = json.loads(request.content)
        authorization = "/managed-authorization/" in request.url.path
        packet = (
            {"protocol": "managed-builder-authorization-v1", "session_id": sid, "turn_id": tid, "operator_role": "ADMIN", "body": body}
            if authorization
            else tool_payload(body, session_id=sid, turn_id=tid, operator_role="ADMIN")
        )
        verify_packet(request.headers[HEADER], packet, tenant=tenant, subject="human:alice", session_id=sid)
        if authorization:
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
        callbacks.append(body)
        assert body["tool_call"]["name"] == "read_current_draft"
        result = {"baseline": None}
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
                "tool_name": "read_current_draft",
                "result": result,
                "result_digest": api._sha(result),
            },
        )

    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(remote))
    descriptor = definition_body(environment)
    assert client.post("/v1/builder/managed-definition", json=descriptor, headers=signed(descriptor, environment)).status_code == 200
    packet = start_body(environment)
    packet["binding"]["plan_input"] = original_input
    response = client.post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["state"] == "failed" and value["complete"] is True and value["result"] is None
    assert value["run_id"] == packet["run_id"] and value["managed_run"]["version"] == "managed-builder-v17"
    assert len(decisions) == 2 and len(callbacks) == 1 and not unused_driver

    async def read():
        async with db.SessionLocal() as session:
            rows = (
                await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == packet["run_id"]).order_by(db.RunEventRow.seq))
            ).all()
            requested = [row for row in rows if row.type == "tool.requested"]
            assert [row.payload["tool"] for row in requested] == ["read_current_draft", "record_requirements"]
            call_id = requested[-1].payload["call_id"]
            result = [row for row in rows if row.type == "tool.result" and row.payload.get("call_id") == call_id]
            assert len(result) == 1 and result[0].payload["status"] == "error"
            assert not [row for row in rows if row.type == "tool.executed" and row.payload.get("call_id") == call_id]
            assert len([row for row in rows if row.type == "model.request"]) == 2
            errors = [row.payload for row in rows if row.type == "run.error"]
            assert len(errors) == 1 and errors[0]["code"] in {"MANAGED_BUILDER_TOOL_CONTRACT", "MANAGED_BUILDER_TOOL_FAILED"}
            assert "synthetic private contract detail" not in json.dumps(errors)
            assert "synthetic revoked source" not in json.dumps(errors)
            run = await session.get(db.Run, packet["run_id"])
            assert run.state == "failed"

    client.portal.call(read)
    replay = client.post("/v1/builder/managed-runs", json=packet, headers=signed(packet, environment))
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert len(decisions) == 2 and len(callbacks) == 1
