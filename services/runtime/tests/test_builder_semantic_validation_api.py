import json
from dataclasses import replace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v3 as semantic
from runtime.api import builder_semantic_validation as api
from runtime.api.auth import Principal, current_principal


@pytest.fixture(scope="session", autouse=True)
def demo_agent():
    """This isolated router has no DB/Run and must not publish the legacy demo.

    Keep the formal gate enabled; the global integration fixture's deprecated
    eval_passed boolean is deliberately insufficient in candidate reproduction.
    """
    return None


def sample():
    raw = '{"tools":[],"opaque":{"enabled":false,"n":null}}'
    segments = [("system_prompt", "literal", "合成整理员", "人设使用合成整理员"),
                ("model_alias", "literal", "local-qwen", "模型使用local-qwen"),
                ("harness", "literal", "mock", "执行器使用mock"),
                ("config", "json", json.loads(raw), "配置采用" + raw)]
    message = "。".join(s[3] for s in segments)
    scope = dict(tenant_id="synthetic", user_id="alice", session_id="test", agent_id="new", version="1",
                 session_revision=1, agent_revision=0, baseline_digest=sources.digest(None))
    turn = dict(turn_id="human", request_id="test", **{k: scope[k] for k in
                ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
                state="planning", message=message, turn_input_digest=sources.digest(message), assistant_result=None)
    bundle = sources.build_bundle(scope, [turn], current_turn_id="human", pending_action_id=None)
    fields = [{"field": field, "kind": kind, "turn_id": "human", "quote": raw if field == "config" else value,
               "pointer": "" if field == "config" else None, "value": value,
               "role_scope": "configuration_value", "context_quote": context}
              for field, kind, value, context in segments]
    wire = dict(protocol=semantic.PROTOCOL, decision="extract", question=None, clarification_reason=None, fields=fields)
    return bundle, wire


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(api.auth, "settings", replace(api.auth.settings, runtime_env="dev", auth_required=True))
    monkeypatch.setenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION", "1")
    monkeypatch.setenv("RUNTIME_EXTERNAL_VALIDATION_ENABLED", "1")
    monkeypatch.setenv("EGRESS_ALLOWLIST", "http://synthetic-provider.test:8085")
    for kind in ("CHAT", "EMBEDDING", "RERANK"):
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_BASE_URL", "http://synthetic-provider.test:8085/v1")
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_MODEL", "synthetic-model")
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_API_KEY", "synthetic-secret")
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[current_principal] = lambda: Principal(
        subject="human:alice", tenant_id="synthetic", auth_method="user", token="synthetic-user")  # noqa: S106 -- synthetic auth fixture
    return app


def response(wire, finish="tool_calls"):
    return {"model": "synthetic-model", "choices": [{"finish_reason": finish, "message": {
        "role": "assistant", "content": "", "tool_calls": [{"id": "call1", "type": "function", "function": {
            "name": api.semantic_version(wire["protocol"]).native_function()["name"],
            "arguments": json.dumps(wire, ensure_ascii=False)}}]}}]}


@pytest.mark.parametrize("protocol", ["builder-semantic-extract-v3", "builder-semantic-extract-v4"])
def test_actual_api_consumes_complete_source_without_trusting_role_as_authority(setup, monkeypatch, protocol):
    bundle, wire = sample()
    if protocol.endswith("v4"):
        wire = {**wire, "protocol": protocol, "fields": [{
            "field": item["field"], "turn_id": item["turn_id"], "role_scope": item["role_scope"],
            "context_start_quote": item["context_quote"].split(item["quote"])[0],
            "selector": {"kind": item["kind"], "quote": item["quote"],
                         **({"pointer": item["pointer"]} if item["kind"] == "json" else {})},
        } for item in wire["fields"]]}
    calls = []

    def transport(request):
        body = json.loads(request.content)
        calls.append(body)
        assert body["max_tokens"] == 512
        assert json.loads(body["messages"][1]["content"]) == api.semantic_version(protocol).planning_source(bundle)
        return httpx.Response(200, json=response(wire))

    monkeypatch.setattr(api, "_transport", httpx.MockTransport(transport))
    with TestClient(setup) as client:
        r = client.post("/v1/builder/semantic-extract", json={"protocol": protocol, "bundle": bundle})
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "completed" and len(calls) == 1
    assert body["extraction"] == wire
    assert body["source_bundle_digest"] == sources.digest(bundle)
    assert body["binding"]["candidate_preview"]["config"]["opaque"] == {"enabled": False, "n": None}
    assert body["creates_run"] is body["authorizes_actions"] is body["binding"]["saveable"] is False


@pytest.mark.parametrize("mode", ["timeout", "truncated", "wrong_source"])
def test_no_retry_and_original_response_preserved_for_failures(setup, monkeypatch, mode):
    bundle, wire = sample()
    if mode == "wrong_source":
        wire["fields"][0]["quote"] = "invented"
    raw = response(wire, "length" if mode == "truncated" else "tool_calls")
    calls = []

    def transport(request):
        calls.append(request)
        if mode == "timeout":
            raise httpx.ReadTimeout("sensitive provider details", request=request)
        return httpx.Response(200, json=raw)

    monkeypatch.setattr(api, "_transport", httpx.MockTransport(transport))
    with TestClient(setup) as client:
        body = client.post("/v1/builder/semantic-extract", json={"protocol": semantic.PROTOCOL, "bundle": bundle}).json()
    assert len(calls) == 1
    assert body["outcome"] == ("unknown" if mode == "timeout" else "failed")
    assert body["binding"] is None
    assert body["raw_response"] == (None if mode == "timeout" else raw)
    assert "sensitive provider details" not in json.dumps(body)


def test_foreign_source_and_disabled_profile_never_dispatch(setup, monkeypatch):
    bundle, _ = sample()
    bundle["scope"]["user_id"] = "bob"
    with TestClient(setup) as client:
        assert client.post("/v1/builder/semantic-extract", json={"protocol": semantic.PROTOCOL, "bundle": bundle}).status_code == 403
        monkeypatch.setenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION", "0")
        assert client.post("/v1/builder/semantic-extract", json={"protocol": semantic.PROTOCOL, "bundle": bundle}).status_code == 503


def test_effective_provider_preflight_catches_egress_reset_without_inference(setup, monkeypatch):
    with TestClient(setup) as client:
        body = client.get("/v1/builder/semantic-provider").json()
        assert body["egress_allowed"] is True and body["provider_request_sent"] is False
        assert body["max_output_tokens"] == 512
        assert "synthetic-secret" not in json.dumps(body)
        monkeypatch.setenv("EGRESS_ALLOWLIST", "http://idp.test")
        body = client.get("/v1/builder/semantic-provider").json()
        assert body["egress_allowed"] is False
