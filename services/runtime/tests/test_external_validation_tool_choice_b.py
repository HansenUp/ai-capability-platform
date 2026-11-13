"""Named native transport only; no real provider/model or inferred tool calls."""

import json
from copy import deepcopy

import httpx
import pytest
from test_external_validation_v1 import config, demo_agent  # noqa: F401 - isolated transport fixtures

from runtime.llm.external_validation_v1 import ExternalValidationClient, ExternalValidationError

NAME = "record_semantic_extraction_v9"
TOOLS = [{"type": "function", "function": {"name": NAME, "parameters": {"type": "object"}}}]
CHOICE = {"type": "function", "function": {"name": NAME}}
MESSAGES = [{"role": "user", "content": "public synthetic input"}]
RAW = {
    "choices": [
        {
            "finish_reason": "tool_calls",
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "call-synthetic", "type": "function", "function": {"name": NAME, "arguments": "{}"}}],
            },
        }
    ]
}


async def test_named_choice_is_exact_and_response_is_preserved(config):  # noqa: F811
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=RAW)

    original = deepcopy(CHOICE)
    result = await ExternalValidationClient(config, transport=httpx.MockTransport(handler)).chat(
        MESSAGES, max_tokens=512, tools=TOOLS, tool_choice=CHOICE
    )
    assert calls[0]["tool_choice"] == original and calls[0]["tools"] == TOOLS
    assert calls[0]["max_tokens"] == 512 and len(calls) == 1
    assert result == RAW and CHOICE == original


async def test_legacy_unspecified_choice_remains_absent(config):  # noqa: F811
    def handler(request):
        assert "tool_choice" not in json.loads(request.content)
        return httpx.Response(200, json=RAW)

    assert await ExternalValidationClient(config, transport=httpx.MockTransport(handler)).chat(MESSAGES, max_tokens=512, tools=TOOLS) == RAW


@pytest.mark.parametrize("status", [400, 422, 503])
async def test_unsupported_named_choice_is_one_original_failure_without_auto_fallback(config, status):  # noqa: F811
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(status, json={"error": "named tool choice unsupported"})

    with pytest.raises(ExternalValidationError) as caught:
        await ExternalValidationClient(config, transport=httpx.MockTransport(handler)).chat(
            MESSAGES, max_tokens=512, tools=TOOLS, tool_choice=CHOICE
        )
    assert caught.value.code == f"EXTERNAL_VALIDATION_HTTP_{status}"
    assert caught.value.outcome == "failed" and len(calls) == 1 and calls[0]["tool_choice"] == CHOICE


async def test_content_json_is_never_translated_into_native_tool_calls(config):  # noqa: F811
    raw = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": '{"protocol":"builder-semantic-extract-v9","operation":"create"}'},
            }
        ]
    }
    result = await ExternalValidationClient(config, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=raw))).chat(
        MESSAGES, max_tokens=512, tools=TOOLS, tool_choice=CHOICE
    )
    assert result == raw and "tool_calls" not in result["choices"][0]["message"]


@pytest.mark.parametrize(
    "choice",
    [
        "auto",
        "required",
        {},
        {"type": "function"},
        {"type": "function", "function": {"name": "not_declared"}},
        {"type": "function", "function": {"name": NAME, "arguments": "{}"}},
        {"type": "function", "function": {"name": NAME}, "extra": True},
    ],
)
async def test_invalid_or_undeclared_named_choice_fails_before_transport(config, choice):  # noqa: F811
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=RAW)

    with pytest.raises(ExternalValidationError, match="INPUT_INVALID"):
        await ExternalValidationClient(config, transport=httpx.MockTransport(handler)).chat(
            MESSAGES, max_tokens=512, tools=TOOLS, tool_choice=choice
        )
    assert calls == []


async def test_named_choice_without_declared_tools_cannot_dispatch(config):  # noqa: F811
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=RAW)

    with pytest.raises(ExternalValidationError, match="INPUT_INVALID"):
        await ExternalValidationClient(config, transport=httpx.MockTransport(handler)).chat(MESSAGES, max_tokens=512, tool_choice=CHOICE)
    assert calls == []


@pytest.mark.parametrize(
    "protocol",
    [
        "builder-semantic-extract-v5",
        "builder-semantic-extract-v6",
        "builder-semantic-extract-v7",
        "builder-semantic-extract-v8",
        "builder-semantic-extract-v9",
    ],
)
def test_production_provider_declaration_and_canonical_config_bind_only_v9_named_choice(config, monkeypatch, protocol):  # noqa: F811
    from runtime.execution import builder_semantic_managed_v1 as managed

    monkeypatch.setattr(managed.ValidationConfig, "from_env", lambda: config)
    declaration = managed.provider_binding(protocol)
    canonical = managed.canonical_fields("synthetic", "planning", protocol)
    assert canonical["config"]["managed_builder"]["provider"] == declaration
    assert declaration["max_output_tokens"] == 512
    if protocol == "builder-semantic-extract-v9":
        assert declaration["tool_choice"] == CHOICE
    else:
        assert "tool_choice" not in declaration
