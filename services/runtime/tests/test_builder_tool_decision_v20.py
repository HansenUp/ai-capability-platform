"""Actual V20 setup/native deadline wiring with fake command output, zero compute."""

import json
from types import SimpleNamespace

import pytest
from test_builder_tool_decision_v16 import read, request

from runtime.execution import builder_tool_decision_v19 as old
from runtime.execution import builder_tool_decision_v20 as v
from runtime.rag import generative_model as engine


def body(remaining=1800):
    return v.build_input(request(), [read()], step=1, remaining_tokens=20000, remaining_seconds=remaining, remaining_native_calls=8)


@pytest.mark.parametrize("remaining,native_seconds", [(1800, 300), (100, 75)])
def test_actual_inference_wiring_uses_separate_deadlines_and_safe_numeric_evidence(monkeypatch, remaining, native_seconds):
    clock = [100.0]
    resource = v.builder_model14
    monkeypatch.setattr(v.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(resource, "_now", lambda: clock[0])
    spec = resource.manifest()

    def verify(**kwargs):
        assert kwargs["deadline"] == 160 if remaining > 60 else 100 + remaining
        clock[0] += 5
        return spec

    def snapshot(*args):
        clock[0] += 10

    monkeypatch.setattr(resource, "verify", verify)
    monkeypatch.setattr(resource, "snapshot", snapshot)
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", v.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", resource.MODEL)
    calls = []

    def command(args, env):
        calls.append(engine._thread_state.deadline)
        if len(calls) == 1:
            clock[0] += 10
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        clock[0] += 20
        raw = {
            "decision": "tool_call",
            "call": {"name": "discover_models", "arguments": {}},
            "question": None,
            "reason_code": None,
            "candidate_digest": None,
        }
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(raw), stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 20 runs"
        )

    monkeypatch.setattr(engine, "_run", command)
    engine._thread_state.deadline = 999
    try:
        result = v.generate_decision(body(remaining))
        evidence = result["evidence"]
        assert calls == [160, 125 + native_seconds]
        assert evidence["setup_elapsed_seconds"] == 25 and evidence["native_elapsed_seconds"] == 20
        assert evidence["native_budget_seconds"] == native_seconds and evidence["preflight_input_tokens"] == 3
        assert evidence["planner_manifest_digest"] == spec["manifest_digest"] == evidence["model_manifest_digest"]
        assert evidence["planner_resource_contract_digest"] == resource.resource_contract_digest()
        assert engine._thread_state.deadline == 999
    finally:
        engine._thread_state.deadline = None


def test_semantic_prompt_schema_guide_and_choice_contract_preserved():
    before = old.build_input(request(), [read()], step=1, remaining_tokens=20000, remaining_seconds=1800, remaining_native_calls=8)
    after = body()
    assert v.SYSTEM != old.SYSTEM and v.PROJECTION_VERSION == "builder-managed-tool-prompt-v11"
    assert v.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v8"
    assert v.decision_schema(after) == old.decision_schema(before) and v.sampling_schema(after) == old.sampling_schema(before)
    assert v.tool_catalog_digest() != old.tool_catalog_digest() and v.choice_contract_digest() == old.choice_contract_digest()
    assert v.raw_tool_definitions() == old.raw_tool_definitions() and v.MAX_NATIVE_CALLS == 8


def test_inference_error_restores_thread_deadline_without_command(monkeypatch):
    resource = v.builder_model14
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", v.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", resource.MODEL)

    def failed(**kwargs):
        raise ValueError("synthetic verification failure")

    monkeypatch.setattr(resource, "verify", failed)
    engine._thread_state.deadline = 777
    try:
        with pytest.raises(ValueError):
            v.infer_once(body())
        assert engine._thread_state.deadline == 777
    finally:
        engine._thread_state.deadline = None


async def test_cancelled_worker_cleans_deadline_and_cancel_without_native(monkeypatch):
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor

    executor = ThreadPoolExecutor(max_workers=1)
    entered = threading.Event()

    def work(actual):
        engine._thread_state.deadline = 123
        entered.set()
        assert engine._thread_state.cancel.wait(2)
        raise engine.GenerativeModelError("RAG_GENERATIVE_CANCELLED", "synthetic cooperative stop")

    async def thread(fn):
        return await asyncio.get_running_loop().run_in_executor(executor, fn)

    monkeypatch.setattr(v, "generate_decision", work)
    monkeypatch.setattr(v.asyncio, "to_thread", thread)
    try:
        task = asyncio.create_task(v.next_action(body()))
        for _ in range(200):
            if entered.is_set():
                break
            await asyncio.sleep(0.001)
        assert entered.is_set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert executor.submit(lambda: (engine._thread_state.deadline, engine._thread_state.cancel)).result() == (None, None)
    finally:
        executor.shutdown(wait=True)


def test_full_candidate_projection_retains_all_four_fields_without_token_claim():
    from test_builder_tool_decision_v13 import candidate

    original = request({"system_prompt": "original", "model_alias": "default-chat", "harness": None, "config": {"opaque": "x" * 6000}})
    proposed = {"system_prompt": "new exact persona", "model_alias": "default-chat", "harness": None, "config": {"opaque": "x" * 6000}}
    complete = v.build_input(
        original,
        [read(original["baseline"]), candidate(proposed)],
        step=2,
        remaining_tokens=20000,
        remaining_seconds=1000,
        remaining_native_calls=6,
    )
    view = v.prompt_view(complete)
    assert view["latest_candidate"]["draft"] == proposed
    assert complete.plan_input.baseline.model_dump(mode="json") == original["baseline"]
    assert v.canonical(view) in v.prompt(complete)
    # Complete opaque extensions are retained even when large: actual tokenizer
    # preflight, not byte counts, decides4096 context admission.
    assert len(v.prompt(complete).encode()) > 12000


def test_compact_prompt_preserves_all_dynamic_fields_and_actual_tool_keys():
    from copy import deepcopy

    from test_builder_tool_decision_v13 import candidate

    baseline = {
        "system_prompt": "source",
        "model_alias": "default-chat",
        "harness": None,
        "config": {"opaque": {"nested": [None, False, 1.0, "unchanged"]}},
    }
    req = request(baseline)
    req["history"] = [{"role": "user", "content": "exact history"}, {"role": "assistant", "content": "exact prior result"}]
    proposed = {**deepcopy(baseline), "system_prompt": "new persona"}
    observations = [read(baseline), candidate(proposed)]
    args = dict(step=2, remaining_tokens=20000, remaining_seconds=1000, remaining_native_calls=6)
    oldbody = old.build_input(req, observations, **args)
    newbody = v.build_input(req, observations, **args)
    before = old.prompt_view(oldbody)
    after = v.prompt_view(newbody)
    for key in ("protocol", "tool_catalog", "projection_digest"):
        before.pop(key)
        after.pop(key)
    assert before == after
    assert oldbody.model_dump(mode="json") == newbody.model_dump(mode="json")
    definitions = {x["name"]: x for x in v.raw_tool_definitions()}
    for item in v.tool_catalog()["tools"]:
        actual = definitions[item["name"]]["input_schema"]
        assert item["argument_keys"] == list(actual.get("properties", {}))
        assert item["required_argument_keys"] == actual.get("required", [])
