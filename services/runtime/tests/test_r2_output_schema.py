"""Strict output constraints: bounded grammar, stream barrier, actual persisted Run outcomes."""
from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from test_runner_stop_reasons import _log, _run_with

from ai_contract import DoneEvent, ErrorEvent, TextEvent, ThinkingEvent, ToolUseEvent, UsageEvent
from ai_contract.output_schema import OutputSchemaError, config_of, validate_output
from runtime import output_schema

SCHEMA = {
    "type": "object", "properties": {"answer": {"type": "string", "minLength": 1}},
    "required": ["answer"], "additionalProperties": False,
}


def contract():
    result = config_of({"output_schema": SCHEMA})
    assert result is not None
    return result


@pytest.mark.parametrize("schema", [None, True, {}, {"type": "object"}, {"type": "array"},
    {"type": "string", "format": "email"}, {"type": "string", "pattern": "(a+)+$"},
    {"type": "string", "$ref": "https://example.invalid/schema"},
    {"type": "string", "$dynamicRef": "#x"}, {"anyOf": [{"type": "string"}]},
    {"type": "string", "maxLength": -1}, {"type": "integer", "minimum": float("nan")},
    {"type": "string", "$schema": "https://json-schema.org/draft-07/schema"},
    {"type": "object", "additionalProperties": False, "required": ["undeclared"]},
    {"type": "number", "properties": {}}, {"type": "string", "items": {"type": "string"}},
])
def test_bad_or_unsupported_schema_never_becomes_unlimited(schema):
    with pytest.raises(OutputSchemaError) as exc:
        config_of({"output_schema": schema})
    assert exc.value.code == "OUTPUT_SCHEMA_CONFIG_INVALID"


def test_snapshot_hash_and_no_schema_config_are_compatible():
    source = {"type": "string", "maxLength": 10}
    frozen = config_of({"output_schema": source})
    source["maxLength"] = 0
    assert frozen is not None and frozen.schema["maxLength"] == 10
    assert config_of({}) is None and config_of(None) is None
    assert config_of({"output_schema": {"maxLength": 10, "type": "string"}}).sha256 == frozen.sha256


@pytest.mark.parametrize(("text", "code"), [
    ('{"answer":"secret-rejected","extra":42}', "OUTPUT_SCHEMA_MISMATCH"),
    ('{"answer":true}', "OUTPUT_SCHEMA_MISMATCH"), ('{}', "OUTPUT_SCHEMA_MISMATCH"),
    ('{"answer":""}', "OUTPUT_SCHEMA_MISMATCH"), ('```json\n{}\n```', "OUTPUT_JSON_INVALID"),
    ('{"answer":"one","answer":"two"}', "OUTPUT_JSON_INVALID"), ('NaN', "OUTPUT_JSON_INVALID"),
    ('{"answer":1e999}', "OUTPUT_JSON_INVALID"), ('{} {}', "OUTPUT_JSON_INVALID"),
])
def test_rejected_instance_never_appears_in_error(text, code):
    with pytest.raises(OutputSchemaError) as exc:
        validate_output(contract(), text)
    assert exc.value.code == code and "secret-rejected" not in str(exc.value)


def test_truncated_json_is_rejected_even_when_parseable():
    with pytest.raises(OutputSchemaError, match="untruncated"):
        validate_output(contract(), '{"answer":"yes"}', "max_tokens")


def test_nested_types_numeric_bounds_and_nullable_contract():
    schema = {"type": "array", "minItems": 1, "maxItems": 2, "items": {
        "type": "object", "properties": {"n": {"type": ["integer", "null"], "minimum": 2, "maximum": 5}},
        "required": ["n"], "additionalProperties": False}}
    c = config_of({"output_schema": schema})
    assert c is not None
    assert validate_output(c, '[{"n":null},{"n":3}]')["status"] == "passed"
    for bad in ['[{"n":true}]', '[{"n":1}]', '[]', '[{"n":6}]']:
        with pytest.raises(OutputSchemaError):
            validate_output(c, bad)


def test_config_and_output_complexity_boundaries():
    with pytest.raises(OutputSchemaError, match="32 KiB"):
        config_of({"output_schema": {"type": "string", "description": "x" * 32768}})
    nested = {"type": "string"}
    for _ in range(14):
        nested = {"type": "array", "items": nested}
    with pytest.raises(OutputSchemaError, match="depth"):
        config_of({"output_schema": nested})
    with pytest.raises(OutputSchemaError) as exc:
        validate_output(contract(), "x" * 262145)
    assert exc.value.code == "OUTPUT_TOO_LARGE"


async def source(events):
    for event in events:
        if isinstance(event, Exception):
            raise event
        yield event


async def test_barrier_waits_until_done_before_releasing_any_chunk_and_closes_source():
    blocked, proceed, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async def stream():
        try:
            yield TextEvent(delta='{"answer":')
            yield TextEvent(delta='"yes"}')
            yield UsageEvent(input_tokens=2, output_tokens=3)
            blocked.set()
            await proceed.wait()
            yield DoneEvent(run_id="r")
        finally:
            closed.set()
    consumer = output_schema.guard_turn(stream(), contract(), "r")
    first = asyncio.create_task(anext(consumer))
    await blocked.wait()
    assert not first.done()
    proceed.set()
    assert isinstance(await first, TextEvent)
    events = [event async for event in consumer]
    assert isinstance(events[-1], DoneEvent) and closed.is_set()


@pytest.mark.parametrize("events", [
    [TextEvent(delta='{"answer":"yes"}'), DoneEvent(run_id="r")],
    [TextEvent(delta='{"answer":"yes"}'), UsageEvent(), UsageEvent(), DoneEvent(run_id="r")],
    [TextEvent(delta='{"answer":"yes"}'), UsageEvent()],
    [UsageEvent(), TextEvent(delta='{"answer":"yes"}'), DoneEvent(run_id="r")],
    [TextEvent(delta="private-rejected-fragment"), ValueError("private-exception-fragment")],
])
async def test_malformed_protocol_fails_without_delivery(events):
    result = [event async for event in output_schema.guard_turn(source(events), contract(), "r")]
    assert not any(isinstance(e, (TextEvent, ThinkingEvent)) for e in result)
    assert any(isinstance(e, ErrorEvent) and e.code == "OUTPUT_PROTOCOL_INVALID" for e in result)
    assert result[-1].stop_reason == "error"
    assert "private-" not in json.dumps([e.model_dump() for e in result])


async def test_tool_turn_keeps_tool_use_but_withholds_non_json_explanation():
    events = [TextEvent(delta="not final JSON"), ThinkingEvent(delta="private"),
              ToolUseEvent(call_id="c", tool_name="echo", input={}), UsageEvent(), DoneEvent(run_id="r", stop_reason="tool_use")]
    result = [e async for e in output_schema.guard_turn(source(events), contract(), "r")]
    assert len(result) == 3 and isinstance(result[0], ToolUseEvent)
    assert result[-1].stop_reason == "tool_use"


@pytest.mark.parametrize(("text", "stop", "code"), [
    ('{"answer":"private-rejected","extra":1}', "end_turn", "OUTPUT_SCHEMA_MISMATCH"),
    ("private-rejected-invalid-json", "end_turn", "OUTPUT_JSON_INVALID"),
    ('{"answer":"private-rejected"}', "max_tokens", "OUTPUT_INCOMPLETE"),
])
def test_real_run_rejects_and_withholds_invalid_output_from_sse_ledger_and_trace(client, monkeypatch, text, stop, code):
    from runtime.observe import tracing
    traced = []
    original = tracing.record_model_content
    def observe(span, prompt, completion, **kwargs):
        traced.append(completion)
        return original(span, prompt, completion, **kwargs)
    monkeypatch.setattr(tracing, "record_model_content", observe)
    name = "strict-" + uuid.uuid4().hex[:10]
    evs, run_id, _ = _run_with(client, name, [[ThinkingEvent(delta="private-rejected-thought"), TextEvent(delta=text),
        UsageEvent(input_tokens=3, output_tokens=4), DoneEvent(run_id="r", stop_reason=stop)]], {"output_schema": SCHEMA})
    assert any(e.get("code") == code for e in evs)
    assert not any(e["type"] in ("text", "thinking") for e in evs)
    assert client.get(f"/v1/runs/{run_id}").json()["state"] == "failed"
    log = _log(client, run_id)
    assert "private-rejected" not in json.dumps(log)
    assert traced == [""]
    response = next(e["payload"] for e in log if e["type"] == "model.response")
    assert response["usage"]["output_tokens"] == 4
    assert response["output_schema"]["status"] == "failed"
    assert evs[-1]["stop_reason"] == "error"


def test_real_run_validated_json_completes_and_binds_evidence_to_schema(client):
    name = "strict-ok-" + uuid.uuid4().hex[:10]
    evs, run_id, _ = _run_with(client, name, [[TextEvent(delta='{"answer":'), TextEvent(delta='"yes"}'),
        UsageEvent(), DoneEvent(run_id="r")]], {"output_schema": SCHEMA})
    assert "".join(e["delta"] for e in evs if e["type"] == "text") == '{"answer":"yes"}'
    assert client.get(f"/v1/runs/{run_id}").json()["state"] == "completed"
    log = _log(client, run_id)
    for kind in ("model.request", "model.response"):
        evidence = next(e["payload"]["output_schema"] for e in log if e["type"] == kind)
        assert evidence["schema_sha256"] == contract().sha256
    assert next(e["payload"]["output_schema"]["status"] for e in log if e["type"] == "model.response") == "passed"


def test_cancelled_run_preserves_reported_usage_without_claiming_schema_passed(client):
    name = "strict-cancel-" + uuid.uuid4().hex[:10]
    evs, run_id, _ = _run_with(client, name, [[TextEvent(delta="cancelled-private-fragment"),
        UsageEvent(output_tokens=11), DoneEvent(run_id="r", stop_reason="cancelled")]], {"output_schema": SCHEMA})
    assert client.get(f"/v1/runs/{run_id}").json()["state"] == "canceled"
    assert not any(e["type"] == "text" for e in evs)
    response = next(e["payload"] for e in _log(client, run_id) if e["type"] == "model.response")
    assert response["usage"]["output_tokens"] == 11
    assert response["output_schema"]["status"] == "cancelled"
    assert "cancelled-private-fragment" not in json.dumps(_log(client, run_id))


def test_tool_round_then_valid_json_uses_schema_only_for_final_output(client):
    name = "strict-tools-" + uuid.uuid4().hex[:10]
    evs, run_id, harness = _run_with(client, name, [
        [TextEvent(delta="tool-private-explanation"), ToolUseEvent(call_id="echo-c", tool_name="echo", input={"text": "hello"}),
         UsageEvent(output_tokens=2), DoneEvent(run_id="r", stop_reason="tool_use")],
        [TextEvent(delta='{"answer":"yes"}'), UsageEvent(output_tokens=3), DoneEvent(run_id="r")],
    ], {"output_schema": SCHEMA, "tools": ["echo"]})
    assert len(harness.seen) == 2
    assert client.get(f"/v1/runs/{run_id}").json()["state"] == "completed"
    assert not any("tool-private-explanation" in str(e) for e in evs)
    log = _log(client, run_id)
    responses = [e["payload"] for e in log if e["type"] == "model.response"]
    assert [e["output_schema"]["status"] for e in responses] == ["tool_turn", "passed"]
    assert [e["usage"]["output_tokens"] for e in responses] == [2, 3]


async def test_tool_round_missing_usage_fails_closed():
    events = [ToolUseEvent(call_id="c", tool_name="echo", input={}), DoneEvent(run_id="r", stop_reason="tool_use")]
    result = [e async for e in output_schema.guard_turn(source(events), contract(), "r")]
    assert not any(isinstance(e, ToolUseEvent) for e in result)
    assert result[0].code == "OUTPUT_PROTOCOL_INVALID"


def test_native_loop_is_rejected_for_schema_but_legacy_unconstrained_is_unchanged():
    from ai_contract import HarnessCapabilities
    class Native:
        def capabilities(self):
            return HarnessCapabilities(name="native", version="test", transport="in-process", loop_owner="harness")
    with pytest.raises(OutputSchemaError) as exc:
        output_schema.validate_harness(contract(), Native())
    assert exc.value.code == "OUTPUT_SCHEMA_UNSUPPORTED"
    output_schema.validate_harness(None, Native())


def test_failed_schema_does_not_invoke_post_model_hook_or_summary(client, monkeypatch):
    from test_s5_hooks import _custom

    from ai_contract import HookPoint
    called = []
    async def spy(params, payload):
        called.append(payload)
        return {"thinking_summary": "should-never-be-shown"}
    _custom(monkeypatch, "strict_post_model_spy", HookPoint.POST_MODEL, spy)
    name = "strict-hook-" + uuid.uuid4().hex[:10]
    evs, run_id, _ = _run_with(client, name, [[TextEvent(delta="invalid-private-output"),
        UsageEvent(output_tokens=1), DoneEvent(run_id="r")]], {
        "output_schema": SCHEMA, "thinking_visibility": "summary",
        "hooks": [{"point": "post_model", "name": "strict_post_model_spy"}],
    })
    assert called == []
    assert not any(e["type"] in {"thinking", "text"} for e in evs)
    assert client.get(f"/v1/runs/{run_id}").json()["state"] == "failed"


async def test_legacy_invalid_snapshot_fails_before_session_or_model_invocation(monkeypatch):
    from test_r2_context_metering import _runner_case
    model, events, ledger, state = await _runner_case({"output_schema": {}}, monkeypatch)
    assert state == "failed" and model.invocations == 0
    assert any(isinstance(e, ErrorEvent) and e.code == "OUTPUT_SCHEMA_CONFIG_INVALID" for e in events)
    assert not any(e.type.value == "model.request" for e in ledger)


async def test_large_output_and_event_flood_are_rejected_without_partial_delivery():
    for events in [
        [TextEvent(delta="x" * 262145), UsageEvent(), DoneEvent(run_id="r")],
        [TextEvent(delta=" ") for _ in range(1025)],
    ]:
        result = [e async for e in output_schema.guard_turn(source(events), contract(), "r")]
        assert result[0].code == "OUTPUT_TOO_LARGE"
        assert not any(isinstance(e, TextEvent) for e in result)
        assert result[-1].stop_reason == "error"
