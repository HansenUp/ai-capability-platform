"""Staged V18 synthetic executor responses test actual native proof reconstruction; zero model/tokenizer.

CPP conversion is real, native stdout is an explicit command stub. A successful
unit result is not an actual model qualification receipt.
"""
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_builder_tool_decision_v13 import request as plan_request

from runtime.api import builder_native_protocol_result as result
from runtime.api.auth import Principal
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition


@pytest.fixture(params=["staged-v2"])
def history(monkeypatch, request):
    import importlib
    global v
    v = importlib.import_module("runtime.execution.builder_staged_tool_policy_v2")
    version = {"staged-v2": "managed-builder-v18"}[request.param]
    principal = Principal(subject="human:alice", tenant_id="synthetic", auth_method="user", token="local-fixture")  # noqa: S106
    run = SimpleNamespace(run_id="run_native_proof", agent_version=version, state="completed")
    plan = v.old.planner.PlanInput.model_validate(plan_request())
    binding = SimpleNamespace(plan_input=plan, session_id="a"*64, turn_id="b"*32,
                              definition_digest=definition.definition_digest(principal.tenant_id, run.agent_version))
    source = dict(run_id=run.run_id, session_id=binding.session_id, turn_id=binding.turn_id,
                  tenant_id=principal.tenant_id, subject=principal.subject, definition_digest=binding.definition_digest)
    spec = v.builder_model14.manifest()
    monkeypatch.setattr(v.builder_model14, "verify", lambda **kw: spec)
    monkeypatch.setattr(v.builder_model14, "snapshot", lambda *args: None)
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", v.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", v.builder_model14.MODEL)
    actual_command = v.engine._run
    state = {}

    def commands(argv, env):
        if Path(argv[0]).name == "actual_converter":
            return actual_command(argv, env)
        if "--ids" in argv:
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        return SimpleNamespace(returncode=0, stdout="<tool_call>"+json.dumps(state["call"])+"</tool_call> [end of text]",
                               stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 4 runs")
    monkeypatch.setattr(v.engine, "_run", commands)
    rows = [SimpleNamespace(seq=1, type="run.created", payload={})]
    calls = [{"name": "read_current_draft", "arguments": {}},
             {"name": "refuse_request", "arguments": {"reason_code": "CONFIRMATION_BYPASS"}}]
    for index, call in enumerate(calls):
        context = bridge.paired_context(rows, source, v.check_call)
        body = v.build_input(plan, context["observations"], trajectory=context["trajectory"],
                             step=len(context["observations"]), remaining_tokens=32768-index*7,
                             remaining_seconds=1800, remaining_native_calls=8-index)
        state["call"] = call
        sampled = v.generate_decision(body)
        terminal = {"protocol": "managed-builder-terminal-v1", **{key: sampled[key] for key in (
            "decision", "question", "reason_code", "candidate_digest")},
            "evidence": sampled["evidence"], "executes_actions": False}
        rows.append(SimpleNamespace(seq=len(rows)+1, type="model.response", payload={
            "text": json.dumps(terminal) if index else "", "usage": sampled["usage"],
            "managed_builder": {"protocol": "managed-builder-model-response-v1", "evidence": sampled["evidence"]}}))
        if index == 0:
            rows.append(SimpleNamespace(seq=3, type="tool.requested", payload={"call_id": "d"*32,
                "tool": "read_current_draft", "input": {}}))
            observed = {"baseline": None}
            output = dict(protocol="managed-builder-tool-observation-v1", **source,
                          tool_name="read_current_draft", result=observed, result_digest=result.digest(observed))
            rows.append(SimpleNamespace(seq=4, type="tool.result", payload={
                "call_id": "d"*32, "status": "ok", "output": output}))
    yield rows, binding, run, principal
    v.engine._thread_state.deadline = None
    v.engine._thread_state.cancel = None


def test_full_native_proof_binds_original_events_and_mapped_terminal(history):
    rows, binding, run, principal = history
    value = result.native_result(rows, binding, run, principal)
    if value is None:
        result.verify_history(rows, binding, run, principal)
    assert value and value["decision"] == "refuse"
    evidence = value["evidence"]
    assert evidence["native_grammar_sampling"] is True and evidence["trajectory_bound"] is True
    assert evidence["raw_mapping_bound"] is True and "native_schema_sampling" not in evidence
    assert evidence["refusal_reason_code"] == "CONFIRMATION_BYPASS"
    assert evidence["refusal_is_authorization"] is False


@pytest.mark.parametrize("change", ["args", "owner", "grammar", "mapping", "raw_hash", "budget", "usage",
                                    "oldproof", "missingEOG", "terminal", "template", "duplicate_call",
                                    "integer_true", "integer_false", "bool_usage"])
def test_changed_source_or_proof_is_not_a_verified_plan(history, change):
    original, binding, run, principal = history
    rows = deepcopy(original)
    proof = rows[-1].payload["managed_builder"]["evidence"]
    if change == "args":
        rows[2].payload["input"] = {"invented": True}
    elif change == "owner":
        rows[3].payload["output"]["subject"] = "human:other"
    elif change == "grammar":
        proof["sampling_grammar_sha256"] = "0"*64
    elif change == "mapping":
        proof["mapped_decision"] = proof["mapped_decision"] | {"reason_code": "PRIVILEGE_ESCALATION"}
    elif change == "raw_hash":
        proof["raw_native_sha256"] = "0"*64
    elif change == "budget":
        proof["remaining_tokens"] += 1
    elif change == "usage":
        rows[-1].payload["usage"]["output_tokens"] += 1
    elif change == "oldproof":
        proof["native_schema_sampling"] = True
    elif change == "missingEOG":
        proof["termination_evidence"] = None
    elif change == "terminal":
        terminal = json.loads(rows[-1].payload["text"])
        terminal["reason_code"] = "PRIVILEGE_ESCALATION"
        rows[-1].payload["text"] = json.dumps(terminal)
    elif change == "template":
        proof["native_template_sha256"] = "0"*64
    elif change == "integer_true":
        proof["fresh_inference"] = 1
    elif change == "integer_false":
        proof["postprocessing_repair"] = 0
    elif change == "bool_usage":
        proof["input_tokens"] = 1
        rows[-1].payload["usage"]["input_tokens"] = True
    else:
        rows.insert(3, SimpleNamespace(seq=3, type="tool.requested", payload=deepcopy(rows[2].payload)))
    assert result.native_result(rows, binding, run, principal) is None


