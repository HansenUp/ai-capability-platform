"""Transport contract tests only. No real model/semantic qualification."""
import json

import httpx
import pytest

from runtime import net
from runtime.llm.external_validation_v1 import (
    EndpointConfig,
    ExternalValidationClient,
    ExternalValidationError,
    ValidationConfig,
)


@pytest.fixture(scope="session", autouse=True)
def demo_agent():
    """Pure MockTransport contracts need no DB/Run or legacy demo publication.

    Override only the inherited test fixture, never the formal quality gate or
    production policy. No test in this module consumes the demo Agent fixture.
    """
    return None


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setenv("EGRESS_ALLOWLIST", "http://validation.invalid:8085")
    def ep(prefix, model):
        return EndpointConfig(f"http://validation.invalid:8085/{prefix}v1", model, "test-secret-never-print")
    return ValidationConfig(ep("", "chat"), ep("emb/", "embedding"), ep("rank/", "rerank"), True)


async def test_all_three_preserve_complete_input_response_and_prefix(config):
    seen = []
    text = "原文完整保留：" + "合成数据" * 2000
    def handler(request):
        body = json.loads(request.content)
        seen.append((request.url.path, body))
        assert request.headers["authorization"] == "Bearer test-secret-never-print"
        if request.url.path.endswith("chat/completions"):
            assert body["messages"][0]["content"] == text
            return httpx.Response(200, json={"model": "chat", "choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": text, "reasoning_content": "complete reason"}}], "usage": {"total_tokens": 123}})
        if request.url.path.endswith("embeddings"):
            assert body["input"] == [text, "b"]
            return httpx.Response(200, json={"data": [{"index": 1, "embedding": [1., 2.]},
                                                     {"index": 0, "embedding": [3., 4.]}]})
        assert body["documents"] == [text, "b"] and body["top_n"] == 2
        return httpx.Response(200, json={"results": [{"index": 1, "relevance_score": .8}, {"index": 0, "relevance_score": .2}]})
    client = ExternalValidationClient(config, transport=httpx.MockTransport(handler))
    chat = await client.chat([{"role": "user", "content": text}], max_tokens=512)
    assert chat["choices"][0]["message"]["content"] == text and chat["usage"]["total_tokens"] == 123
    assert (await client.embed([text, "b"]))["data"][0]["index"] == 1
    assert (await client.rerank("query", [text, "b"]))["results"][0]["index"] == 1
    assert [x[0] for x in seen] == ["/v1/chat/completions", "/emb/v1/embeddings", "/rank/v1/rerank"]


@pytest.mark.parametrize("status", [301, 401, 429, 500])
async def test_status_no_retry_or_secret_in_exception(config, status):
    calls = []
    def handler(request):
        calls.append(1)
        return httpx.Response(status, text="test-secret-never-print", headers={"location": "http://evil.invalid/v1"})
    client = ExternalValidationClient(config, transport=httpx.MockTransport(handler))
    with pytest.raises(ExternalValidationError) as caught:
        await client.embed(["synthetic"])
    assert caught.value.code == f"EXTERNAL_VALIDATION_HTTP_{status}"
    assert caught.value.outcome == "failed" and len(calls) == 1
    assert "secret" not in str(caught.value) and "secret" not in repr(config)


@pytest.mark.parametrize("error,outcome", [(httpx.ReadTimeout, "unknown"), (httpx.ReadError, "unknown"),
                                         (httpx.ConnectError, "failed")])
async def test_transport_unknown_without_retry(config, error, outcome):
    calls = []
    def handler(request):
        calls.append(1)
        raise error("test-secret-never-print", request=request)
    with pytest.raises(ExternalValidationError) as caught:
        await ExternalValidationClient(config, transport=httpx.MockTransport(handler)).embed(["synthetic"])
    assert caught.value.outcome == outcome and len(calls) == 1
    assert "secret" not in str(caught.value)


async def test_egress_wraps_even_injected_transport(config, monkeypatch):
    monkeypatch.setenv("EGRESS_ALLOWLIST", "")
    def handler(request):
        pytest.fail("must not dispatch")
    with pytest.raises(ExternalValidationError, match="EGRESS_DENIED"):
        await ExternalValidationClient(config, transport=httpx.MockTransport(handler)).embed(["synthetic"])


@pytest.mark.parametrize("payload", [
    {"data": [{"index": 0, "embedding": [1.]}, {"index": 0, "embedding": [2.]}]},
    {"data": [{"index": 0, "embedding": [1.]}, {"index": 1, "embedding": [1., 2.]}]},
    {"data": [{"index": 0, "embedding": [True]}, {"index": 1, "embedding": [2.]}]},
    {"data": [{"index": 0, "embedding": []}, {"index": 1, "embedding": []}]},
])
async def test_embedding_invalid_indexes_dimensions_and_values(config, payload):
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
    with pytest.raises(ExternalValidationError, match="EMBEDDING_INVALID"):
        await client.embed(["a", "b"])


@pytest.mark.parametrize("payload", [
    {"results": [{"index": 0, "relevance_score": 1}]},
    {"results": [{"index": 0, "relevance_score": 1}, {"index": 0, "relevance_score": 2}]},
    {"results": [{"index": 0, "relevance_score": True}, {"index": 1, "relevance_score": 2}]},
])
async def test_rerank_requires_all_documents_valid_once(config, payload):
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
    with pytest.raises(ExternalValidationError, match="RERANK_INVALID"):
        await client.rerank("q", ["a", "b"])


async def test_chat_length_never_repaired_or_accepted(config):
    payload = {"choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": '{"partial":'}}]}
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
    with pytest.raises(ExternalValidationError, match="CHAT_INCOMPLETE"):
        await client.chat([{"role": "user", "content": "a"}], max_tokens=512)


async def test_response_model_mismatch(config):
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"model": "other"})))
    with pytest.raises(ExternalValidationError, match="MODEL_MISMATCH"):
        await client.embed(["a"])


def test_disabled_config_and_egress_audit(monkeypatch):
    monkeypatch.delenv("RUNTIME_EXTERNAL_VALIDATION_ENABLED", raising=False)
    with pytest.raises(ExternalValidationError, match="DISABLED"):
        ValidationConfig.from_env()
    assert net.audit_sources(["services/runtime/src/runtime/llm/external_validation_v1.py"]) == []


@pytest.mark.parametrize("url", ["http://user:key@invalid/v1", "http://invalid/v1?key=x", "http://invalid/v1#x", "file:///v1"])
def test_credential_or_query_url_invalid(url):
    with pytest.raises(ExternalValidationError, match="CONFIG_INVALID"):
        EndpointConfig(url, "model", "test-key")


async def test_disabled_never_dispatches(config):
    from dataclasses import replace
    def handler(request):
        pytest.fail("disabled validation must not dispatch")
    client = ExternalValidationClient(replace(config, enabled=False), transport=httpx.MockTransport(handler))
    with pytest.raises(ExternalValidationError, match="DISABLED"):
        await client.embed(["synthetic"])


@pytest.mark.parametrize("raw", [b'not json', b'{"error":{"message":"test-secret-never-print"}}', b'[]'])
async def test_invalid_or_error_response_safe(config, raw):
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=raw)))
    with pytest.raises(ExternalValidationError, match="RESPONSE_INVALID") as caught:
        await client.embed(["synthetic"])
    assert "secret" not in str(caught.value)


async def test_nonfinite_embedding_rejected(config):
    raw = b'{"data":[{"index":0,"embedding":[NaN,1]}]}'
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=raw)))
    with pytest.raises(ExternalValidationError, match="EMBEDDING_INVALID"):
        await client.embed(["synthetic"])


async def test_explicit_thinking_and_structured_format_pass_unchanged(config):
    tools = [{"type": "function", "function": {"name": "extract", "parameters": {"type": "object"}}}]
    def handler(request):
        body = json.loads(request.content)
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["response_format"] == {"type": "json_object"}
        assert body["tools"] == tools and body["max_tokens"] == 512
        return httpx.Response(200, json={"choices": [{"finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": None, "tool_calls": [{"id": "call1", "type": "function", "function": {
                "name": "extract", "arguments": '{"quote":"original"}'}}]}}]})
    client = ExternalValidationClient(config, transport=httpx.MockTransport(handler))
    response = await client.chat([{"role": "user", "content": "original"}], max_tokens=512, tools=tools,
                                 response_format={"type": "json_object"}, enable_thinking=False)
    assert response["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] == '{"quote":"original"}'


@pytest.mark.parametrize("finish,message", [
    ("tool_calls", {"role": "assistant", "content": None, "tool_calls": []}),
    ("tool_calls", {"role": "assistant", "tool_calls": [None]}),
    ("tool_calls", {"role": "assistant", "tool_calls": [{"id": "x", "type": "function", "function": {"name": "x", "arguments": {}}}]}),
    ("stop", {"role": "assistant", "content": None, "tool_calls": []}),
    ("stop", {"role": "assistant", "content": "", "reasoning_content": "only reasoning"}),
])
async def test_chat_malformed_tool_or_reasoning_only_not_accepted(config, finish, message):
    payload = {"choices": [{"finish_reason": finish, "message": message}]}
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
    with pytest.raises(ExternalValidationError, match="CHAT_INVALID"):
        await client.chat([{"role": "user", "content": "synthetic"}], max_tokens=512)


async def test_explicit_response_model_identity_does_not_rewrite_request_or_response(config):
    from dataclasses import replace
    endpoint = replace(config.embedding, expected_response_model="server-fixed-identity")
    def handler(request):
        assert json.loads(request.content)["model"] == "embedding"
        return httpx.Response(200, json={"model": "server-fixed-identity", "data": [{"index": 0, "embedding": [1.]}]})
    client = ExternalValidationClient(replace(config, embedding=endpoint), transport=httpx.MockTransport(handler))
    result = await client.embed(["synthetic"])
    assert result["model"] == "server-fixed-identity"


def test_env_explicit_server_identity_is_not_normalized(monkeypatch):
    monkeypatch.setenv("RUNTIME_EXTERNAL_VALIDATION_ENABLED", "1")
    for kind in ("CHAT", "EMBEDDING", "RERANK"):
        prefix = f"RUNTIME_EXTERNAL_{kind}_"
        monkeypatch.setenv(prefix + "BASE_URL", "http://validation.invalid:8085/v1")
        monkeypatch.setenv(prefix + "MODEL", "Qwen/Qwen3-Embedding-8B")
        monkeypatch.setenv(prefix + "API_KEY", "test-key")
    declared = "/data2/models/Qwen/Qwen3-Embedding-8B"
    monkeypatch.setenv("RUNTIME_EXTERNAL_EMBEDDING_EXPECTED_RESPONSE_MODEL", declared)
    config = ValidationConfig.from_env()
    assert config.embedding.expected_response_model == declared
    assert config.embedding.model == "Qwen/Qwen3-Embedding-8B"


async def test_explicit_expected_identity_requires_response_model(config):
    from dataclasses import replace
    client = ExternalValidationClient(replace(config, embedding=replace(config.embedding, expected_response_model="fixed")),
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.]}]})))
    with pytest.raises(ExternalValidationError, match="MODEL_MISMATCH"):
        await client.embed(["synthetic"])


@pytest.mark.parametrize("payload,code", [
    ({"model": "different", "data": [{"index": 0, "embedding": [1.]}]}, "MODEL_MISMATCH"),
    ({"choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": "incomplete"}}]}, "CHAT_INCOMPLETE"),
])
async def test_observer_retains_consumed_failure_without_accepting(config, payload, code):
    observed = []
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)),
                                      response_observer=observed.append)
    with pytest.raises(ExternalValidationError, match=code):
        if code == "MODEL_MISMATCH":
            await client.embed(["synthetic"])
        else:
            await client.chat([{"role": "user", "content": "synthetic"}], max_tokens=512)
    assert observed == [payload]
    assert "test-secret-never-print" not in json.dumps(observed)


async def test_observer_mutation_cannot_repair_response(config):
    payload = {"model": "different", "data": [{"index": 0, "embedding": [1.]}]}
    def observer(value):
        value["model"] = "embedding"
    client = ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)),
                                      response_observer=observer)
    with pytest.raises(ExternalValidationError, match="MODEL_MISMATCH"):
        await client.embed(["synthetic"])


async def test_observer_failure_safe_unknown_no_retry(config):
    calls = []
    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.]}]})
    def observer(value):
        raise RuntimeError("test-secret-never-print")
    client = ExternalValidationClient(config, transport=httpx.MockTransport(handler), response_observer=observer)
    with pytest.raises(ExternalValidationError, match="EVIDENCE_FAILED") as caught:
        await client.embed(["synthetic"])
    assert caught.value.outcome == "unknown" and len(calls) == 1
    assert "secret" not in str(caught.value)
