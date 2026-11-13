"""Product HTTP integration retains the original private Run through interaction."""
from __future__ import annotations

from test_r2_draft_debug import body, debug_client, evidence, headers  # noqa: F401

from runtime.harness import registry
from runtime.harness.mock import MockHarness


def test_private_interactive_http_ack_input_resume_receipt(debug_client, client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_INTERACTIVE", "1")
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    http, provider = debug_client
    config = {"tools": [], "user_input": True, "draft_lifecycle": {"policy": "local-interactive-draft-v1"}}
    request = body(execution_mode="local_real", mock_override=False)
    request["snapshot"]["config"] = config
    request["text"] = '!tool request_user_input {"prompt":"请选择合成颜色","schema":{"type":"string"}}'
    request = body(**request)
    credential = headers(provider)
    prepared = http.post("/v1/draft-debug/attempts", headers=credential, json=request)
    assert prepared.status_code == 200, prepared.text
    row = prepared.json()
    path = "/v1/draft-debug/attempts/" + row["attempt_id"]
    response = http.post(path + "/execute", headers=credential, json=evidence(row))
    assert response.status_code == 200, response.text
    row = response.json()
    run_id = row["result"]["run_id"]
    assert row["status"] == "COMMITTED" and row["result"]["execution_status"] == "awaiting_input"
    assert row["result"]["terminal"] is False
    assert row["result"]["quality_capture_supported"] is False
    assert client.post(f"/v1/runs/{run_id}/cancel", headers=credential).status_code == 409  # explicit ACK first
    ack = http.post(path + "/acknowledge", headers=credential, json=evidence(row))
    assert ack.status_code == 200, ack.text
    records = client.get(f"/v1/runs/{run_id}/events", headers=credential)
    assert records.status_code == 200, records.text
    pending = next(item for item in records.json() if item["type"] == "input.requested")
    answer = {"kind": "answer", "call_id": pending["payload"]["call_id"], "value": "蓝色"}
    response = client.post(f"/v1/runs/{run_id}/input", headers=credential, json=answer)
    assert response.status_code == 200, response.text
    assert client.post(f"/v1/runs/{run_id}/input", headers=credential, json=answer).status_code == 409
    resumed = client.post(f"/v1/runs/{run_id}/resume", headers=credential, json={})
    assert resumed.status_code == 200, resumed.text
    assert '"stop_reason":"end_turn"' in resumed.text
    latest = http.get(path, headers=credential).json()
    assert latest["acknowledged"] and latest["result"]["run_id"] == run_id
    assert latest["result"]["execution_status"] == "completed"
    assert latest["result"]["quality_capture_ready"] is False
    assert "蓝色" in latest["result"]["text"]
    assert client.post(f"/v1/runs/{run_id}/resume", headers=credential, json={}).status_code == 409
