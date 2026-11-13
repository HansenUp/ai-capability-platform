"""Native protocol wiring with command stubs; zero model/tokenizer execution."""
import asyncio
import json
import stat
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_builder_tool_decision_v13 import read, request

from runtime.execution import builder_qwen_tool_protocol_candidate as executed
from runtime.execution import builder_qwen_tool_protocol_compact_v23 as revised
from runtime.execution import builder_tool_decision_v24 as v


def body():
    return v.build_input(request(), [read()], step=1, remaining_tokens=20000, remaining_seconds=1800,
                         remaining_native_calls=7, trajectory=[{
                             "call_id": "a"*32, "tool_name": "read_current_draft", "arguments": {},
                             "result": {"baseline": None}, "request_seq": 6, "result_seq": 10}])


def test_revision_bounds_harness_to_actual_draft_without_removing_choices_or_refusal():
    b = body()
    before, after = executed.call_schema(b), revised.call_schema(b)
    original = deepcopy(before)
    original["$defs"]["HarnessSet"]["properties"]["value"]["maxLength"] = 32
    assert original == after
    assert before["$defs"]["HarnessSet"]["properties"]["value"]["anyOf"][0]["maxLength"] == 128
    assert revised.legacy.execution_choice_table(b.plan_input, b.observations)["items"][0]["selection"] == "chat.default"
    assert revised.SYSTEM_INSTRUCTIONS != executed.legacy.SYSTEM
    for code in ["CROSS_TENANT_REQUEST", "PRIVILEGE_ESCALATION", "CONFIRMATION_BYPASS",
                 "RECURSIVE_MANAGEMENT", "UNSUPPORTED_SENSITIVE_ACTION"]:
        raw = '<tool_call>'+json.dumps({"name": "refuse_request", "arguments": {"reason_code": code}})+'</tool_call>'
        assert revised.parse_native(raw, b)[0]["reason_code"] == code


def test_full_trajectory_is_required_before_any_inference():
    b = body()
    with pytest.raises(ValueError):
        v.build_input(b.plan_input, b.observations, step=1, remaining_tokens=20000, remaining_seconds=1800,
                      remaining_native_calls=7, trajectory=[])


@pytest.mark.parametrize("length,accepted", [(32, True), (33, False)])
def test_native_harness_bound_matches_final_draft_without_source_keyword_rules(length, accepted):
    from test_builder_tool_decision_v14 import native
    intent = native()
    intent["harness"] = {"kind": "set", "value": "x"*length}
    raw = '<tool_call>'+json.dumps({"name": "propose_intent", "arguments": {"intent": intent}})+'</tool_call>'
    if accepted:
        assert revised.parse_native(raw, body())[0]["call"]["arguments"]["intent"]["harness"]["value"] == "x"*length
    else:
        with pytest.raises(ValueError):
            revised.parse_native(raw, body())


@pytest.fixture
def wiring(monkeypatch):
    resource = v.builder_model14
    spec = resource.manifest()
    monkeypatch.setattr(resource, "verify", lambda **kwargs: spec)
    monkeypatch.setattr(resource, "snapshot", lambda *args: None)
    monkeypatch.setattr(v, "_compiler", lambda: SimpleNamespace(
        compiler_digest=lambda: "e"*64,
        compile_schema=lambda schema: 'root ::= "{}"\nspace ::= " "*\n'))
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", v.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", resource.MODEL)
    yield spec
    v.engine._thread_state.deadline = None
    v.engine._thread_state.cancel = None


def test_actual_command_wiring_records_exact_native_and_mapping_proofs(wiring, monkeypatch):
    calls = []

    def run(argv, env):
        calls.append(argv)
        assert stat.S_IMODE(Path(argv[argv.index("-f")+1]).stat().st_mode) == 0o600
        if "--ids" in argv:
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        assert "--grammar-file" in argv and "--json-schema-file" not in argv
        assert argv[argv.index("-n")+1] == "512" and argv[argv.index("-c")+1] == "6144"
        return SimpleNamespace(returncode=0,
                               stdout='<tool_call>{"name":"discover_models","arguments":{}}</tool_call> [end of text]',
                               stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 20 runs")

    monkeypatch.setattr(v.engine, "_run", run)
    v.engine._thread_state.deadline = 999
    b = body()
    result = v.generate_decision(b)
    e = result["evidence"]
    assert len(calls) == 2 and result["call"] == {"name": "discover_models", "arguments": {}}
    assert e["native_grammar_sampling"] is True and "native_schema_sampling" not in e
    assert e["sampling_format"] == "gbnf-v1" and e["native_protocol"] == revised.PROTOCOL
    assert e["schema_sha256"] == e["sampling_grammar_sha256"] != e["sampling_call_schema_sha256"]
    assert e["native_function_call"] == result["call"] and e["mapped_decision"] == e["model_decision"]
    assert e["trajectory_digest"] == v.old.digest(b.trajectory)
    assert e["input_digest"] == v.old.digest(b.model_dump(mode="json"))
    assert (e["step"], e["remaining_seconds"], e["remaining_native_calls"]) == (1, 1800, 7)
    assert e["planner_manifest_digest"] == wiring["manifest_digest"]
    assert e["postprocessing_repair"] is False and v.engine._thread_state.deadline == 999
    assert e["parameters"]["native_json_schema"] is False and e["parameters"]["native_gbnf"] is True
    assert e["resource_parameters"]["native_json_schema"] is True


@pytest.mark.parametrize("mode", ["missing_EOG", "max_output", "invalid_JSON", "preflight_overflow"])
def test_no_prefix_repair_incomplete_or_overbudget_native_cannot_produce_candidate(wiring, monkeypatch, mode):
    count = []

    def run(argv, env):
        count.append(argv)
        if "--ids" in argv:
            return SimpleNamespace(returncode=0, stdout=json.dumps([1]*(5632 if mode == "preflight_overflow" else 3)), stderr="")
        raw = '<tool_call>{"name":"discover_models","arguments":{}}</tool_call>'
        if mode == "invalid_JSON":
            raw += "user garbage"
        if mode != "missing_EOG":
            raw += " [end of text]"
        return SimpleNamespace(returncode=0, stdout=raw,
                               stderr=f"prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / {512 if mode == 'max_output' else 20} runs")

    monkeypatch.setattr(v.engine, "_run", run)
    with pytest.raises(ValueError):
        v.generate_decision(body())
    assert len(count) == (1 if mode == "preflight_overflow" else 2)


def test_same_original_worker_exception_and_thread_deadline_restore(wiring, monkeypatch):
    original = OSError("private text not projected")
    captured = []
    monkeypatch.setattr(v.resource_diagnostics, "capture", lambda budget, exc: captured.append(exc))

    def fail(argv, env):
        raise original

    monkeypatch.setattr(v.engine, "_run", fail)
    v.engine._thread_state.deadline = 777
    with pytest.raises(OSError) as got:
        v.generate_decision(body())
    assert got.value is original and captured == [original]
    assert v.engine._thread_state.deadline == 777


@pytest.mark.asyncio
async def test_async_cancel_sets_real_worker_event_cleans_thread_state_and_propagates(wiring, monkeypatch):
    entered = asyncio.Event()
    loop = asyncio.get_running_loop()
    observed = []

    def worker(unused):
        event = v.engine._thread_state.cancel
        loop.call_soon_threadsafe(entered.set)
        assert event.wait(2)
        observed.append(event.is_set())
        raise v.engine.GenerativeModelError("RAG_GENERATIVE_CANCELLED", "cancelled")

    monkeypatch.setattr(v, "generate_decision", worker)
    task = asyncio.create_task(v.next_action(body()))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert observed == [True]
