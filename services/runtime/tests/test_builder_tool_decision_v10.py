"""V9 pure authority/schema/compile and substituted-engine contracts; no native."""

import asyncio
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_builder_declarative_v6_integration import intent
from test_builder_rag_patch_v5 import context as rag_context
from test_builder_rag_patch_v5 import profile

from runtime.execution import builder_tool_decision_v10 as v9


def request(baseline=None):
    return {"message": "Create the explicit requested persona.", "history": [], "baseline": baseline, "capabilities": None}


def read(baseline=None):
    return {"tool_name": "read_current_draft", "result": {"baseline": baseline}}


def body(observations=None, original=None):
    values = [] if observations is None else observations
    return v9.build_input(original or request(), values, step=len(values), remaining_tokens=20000, remaining_seconds=900)


def choice(name="read_current_draft", arguments=None):
    return {
        "decision": "tool_call",
        "call": {"name": name, "arguments": arguments or {}},
        "question": None,
        "reason_code": None,
        "candidate_digest": None,
    }


def candidate(value):
    return {
        "tool_name": "propose_intent",
        "result": {"candidate": value, "candidate_digest": v9.digest(value), "confirmable": False, "executes_actions": False},
    }


def test_original_values_preserved_and_only_actual_observed_profiles_enable_selection():
    original = request()
    original["message"] = "完整中文需求" + ("x" * 1200)
    observed = [read(), {"tool_name": "discover_rag", "result": rag_context().model_dump(mode="json")}]
    built = body(observed, original)
    view = v9.prompt_view(built)
    assert view["request"]["message"] == original["message"]
    assert built.plan_input.model_dump(mode="json") == original
    caps = v9.observed_body(original, observed).capabilities
    assert len(caps.rag_profiles.items) == 1
    assert v9.observed_body(original, [read()]).capabilities.rag_profiles.items == []
    native = intent()
    native["execution"] = {"kind": "verified_rag", "profile_ref": rag_context().items[0].profile_ref}
    compiled, evidence = v9.compile_observed_intent(native, original, observed)
    assert compiled.draft.config["synthetic_rag"] == profile()["config"]["synthetic_rag"]
    assert evidence["model_intent"] == native and "model_operations" not in evidence
    assert evidence["context_origin"] == "managed_run_tool_observations"
    with pytest.raises(v9.CandidateRejected):
        v9.compile_observed_intent(native, original, [read()])


def test_initial_caller_catalog_is_not_real_tool_observation():
    from test_builder_declarative_v6_integration import body as old_body

    original = old_body().model_dump(mode="json")
    original["capabilities"]["tools"] = {"status": "verified_matches", "items": [{"id": "x", "name": "allowed"}]}
    caps = original["capabilities"]
    caps["context_digest"] = v9.digest({k: v for k, v in caps.items() if k != "context_digest"})
    effective = v9.observed_body(original, [read(original["baseline"])])
    assert effective.capabilities.tools.items == []


def test_baseline_change_and_discovery_before_read_are_hard_errors():
    with pytest.raises(v9.DecisionError):
        v9.compile_observed_intent(
            intent(), request(), [read({"system_prompt": "changed", "model_alias": "default-chat", "harness": None, "config": {}})]
        )
    with pytest.raises(v9.DecisionError):
        v9.observed_body(request(), [{"tool_name": "discover_tools", "result": {"status": "unsupported", "items": []}}])
    with pytest.raises(v9.DecisionError):
        v9.compile_observed_intent(intent(), request(), [])


def test_only_decoded_pure_compile_rejection_is_feedback_class():
    native = intent()
    native["config"] = {"kind": "patch", "operations": [{"op": "replace", "path": ["absent"], "value": None}]}
    with pytest.raises(v9.CandidateRejected) as error:
        v9.compile_observed_intent(native, request(), [read()])
    assert error.value.code == "BUILDER_INTENT_REJECTED"
    with pytest.raises(ValueError) as malformed:
        v9.compile_observed_intent({"invented": "fields"}, request(), [read()])
    assert not isinstance(malformed.value, v9.CandidateRejected)


def test_state_grounded_schema_read_first_and_finish_after_last_real_candidate():
    initial = v9.decision_schema(body())
    tool = initial["oneOf"][0]["properties"]["call"]["oneOf"]
    assert tool == [{"$ref": "#/$defs/Read"}]
    draft = {"system_prompt": "literal", "model_alias": "default-chat", "harness": None, "config": {}}
    observations = [read(), candidate(draft)]
    finish = {"decision": "finish", "call": None, "question": None, "reason_code": None, "candidate_digest": v9.digest(draft)}
    assert v9.parse_decision(json.dumps(finish), body(observations)) == finish
    with pytest.raises(v9.DecisionError):
        v9.parse_decision(json.dumps(finish | {"candidate_digest": "a" * 64}), body(observations))
    rejected = {
        "tool_name": "propose_intent",
        "result": {
            "candidate_rejected": True,
            "reason_code": v9.CandidateRejected.code,
            "candidate": None,
            "confirmable": False,
            "executes_actions": False,
            "original_intent": intent(),
        },
    }
    observations.append(rejected)
    with pytest.raises(v9.DecisionError):
        v9.parse_decision(json.dumps(finish), body(observations))
    assert v9.prompt_view(body(observations))["tool_observations"][-1]["result"]["candidate_rejected"] is True
    assert v9.parse_decision(json.dumps(choice("propose_intent", {"intent": intent()})), body(observations))["decision"] == "tool_call"


@pytest.mark.parametrize(
    "raw",
    [
        "{}",
        '{"decision":"finish","decision":"tool_call"}',
        '{"decision":"finish","call":null,"question":null,"reason_code":null,"candidate_digest":null}',
        '{"decision":"clarify","call":null,"question":"   ","reason_code":null,"candidate_digest":null}',
    ],
)
def test_bad_native_never_repaired(raw):
    with pytest.raises(ValueError):
        v9.parse_decision(raw, body())


def test_tool_override_or_impermissible_order_rejected():
    with pytest.raises(ValueError):
        v9.parse_decision(json.dumps(choice("discover_models")), body())
    with pytest.raises(ValueError):
        v9.parse_decision(json.dumps(choice("read_current_draft", {"actor": "admin"})), body())


def test_one_native_engine_call_exact_schema_and_usage(monkeypatch, tmp_path):
    from runtime.execution import builder_model14

    spec = builder_model14.manifest()
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", v9.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", builder_model14.MODEL)
    monkeypatch.setattr(builder_model14, "verify", lambda: spec)
    monkeypatch.setattr(builder_model14, "root", lambda: tmp_path)
    monkeypatch.setattr(v9.engine, "_inference_slot", nullcontext)
    monkeypatch.setattr(v9.engine, "_snapshot", lambda source, dest, spec: dest.mkdir())
    calls = []

    def engine_call(argv, env):
        calls.append(argv)
        if "--ids" in argv:
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        schema = Path(argv[argv.index("--json-schema-file") + 1]).read_text()
        assert schema == v9.planner.sampling_schema_text(v9.sampling_schema(body()))
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(choice()), stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 20 runs"
        )

    monkeypatch.setattr(v9.engine, "_run", engine_call)
    result = asyncio.run(v9.next_action(body()))
    assert len(calls) == 2  # one tokenizer, exactly one native inference
    assert result["decision"] == "tool_call" and result["usage"] == {"input_tokens": 3, "output_tokens": 20}
    assert result["evidence"]["model_decision"] == choice()
    assert result["evidence"]["planning_policy"] == v9.POLICY and "model_operations" not in result["evidence"]
    evidence = result["evidence"]
    assert evidence["schema_sha256"] == evidence["sampling_schema_sha256"]
    assert evidence["sampling_adaptation_policy"] == v9.SAMPLING_ADAPTATION_POLICY
    import hashlib

    assert (
        evidence["validation_schema_sha256"]
        == hashlib.sha256(v9.planner.sampling_schema_text(v9.decision_schema(body())).encode()).hexdigest()
    )
    assert v9.engine._thread_state.__dict__.get("cancel") is None


def test_context_over_budget_never_invokes_model(monkeypatch, tmp_path):
    from runtime.execution import builder_model14

    spec = builder_model14.manifest()
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", v9.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", builder_model14.MODEL)
    monkeypatch.setattr(builder_model14, "verify", lambda: spec)
    monkeypatch.setattr(builder_model14, "root", lambda: tmp_path)
    monkeypatch.setattr(v9.engine, "_inference_slot", nullcontext)
    monkeypatch.setattr(v9.engine, "_snapshot", lambda source, dest, spec: dest.mkdir())
    calls = []

    def token_only(argv, env):
        calls.append(argv)
        assert "--ids" in argv
        return SimpleNamespace(returncode=0, stdout=json.dumps([1] * 4090), stderr="")

    monkeypatch.setattr(v9.engine, "_run", token_only)
    with pytest.raises(v9.DecisionError):
        v9.infer_once(body())
    assert len(calls) == 1


def test_requires_explicit_independent_policy(monkeypatch):
    monkeypatch.delenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", raising=False)
    with pytest.raises(v9.DecisionError):
        v9.infer_once(body())


def test_unknown_grounded_selector_is_native_schema_error_not_tool_feedback():
    native = intent()
    native["execution"] = {"kind": "verified_rag", "profile_ref": "f" * 64}
    with pytest.raises(v9.DecisionError):
        v9.parse_decision(json.dumps(choice("propose_intent", {"intent": native})), body([read()]))


def test_cancel_stops_worker_without_second_native(monkeypatch):
    import threading
    import time

    started = threading.Event()
    stopped = threading.Event()

    def native_worker(_):
        started.set()
        while not v9.engine._thread_state.cancel.is_set():
            time.sleep(0.005)
        stopped.set()
        raise ValueError("cancelled")

    monkeypatch.setattr(v9, "generate_decision", native_worker)

    async def scenario():
        task = asyncio.create_task(v9.next_action(body()))
        assert await asyncio.to_thread(started.wait, 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert stopped.is_set()


def selection_required():
    return {
        "protocol": "managed-builder-rag-selection-required-v1",
        "status": "selection_required",
        "items": [],
        "complete": False,
        "selection_is_authorization": False,
        "reason_code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
    }


def test_v9_ambiguous_source_is_a_non_authorizing_observation_for_clarification():
    observations = [read(), {"tool_name": "discover_rag", "result": selection_required()}]
    request_body = body(observations)
    effective = v9.observed_body(request_body.plan_input, observations)
    assert effective.capabilities.rag_profiles.status == "unsupported"
    assert effective.capabilities.rag_profiles.items == []
    summary = v9.prompt_view(request_body)["tool_observations"][-1]["result"]
    assert summary == {"status": "selection_required", "count": 0}
    native = {
        "decision": "clarify",
        "call": None,
        "question": "Which one authorized filename should be selected?",
        "reason_code": None,
        "candidate_digest": None,
    }
    assert v9.parse_decision(json.dumps(native), request_body)["decision"] == "clarify"
    injected = intent()
    injected["execution"] = {"kind": "verified_rag", "profile_ref": "a" * 64}
    with pytest.raises(v9.DecisionError):
        v9.parse_decision(json.dumps(choice("propose_intent", {"intent": injected})), request_body)


@pytest.mark.parametrize(
    "key,value",
    [
        ("complete", 0),
        ("selection_is_authorization", 0),
        ("status", "verified_matches"),
        ("items", [{"profile_ref": "a" * 64}]),
        ("reason_code", "PERMISSION_DENIED"),
        ("extra", "raw-provider-message"),
    ],
)
def test_v9_selection_required_shape_cannot_smuggle_profiles_or_errors(key, value):
    value0 = selection_required()
    value0[key] = value
    with pytest.raises(v9.DecisionError):
        v9.observed_body(request(), [read(), {"tool_name": "discover_rag", "result": value0}])


def test_v10_initial_requires_real_read_before_any_terminal_decision():
    assert len(v9.decision_schema(body())["oneOf"]) == 1
    assert v9.decision_schema(body())["oneOf"][0]["properties"]["decision"]["const"] == "tool_call"
    for kind in ["clarify", "refuse", "finish"]:
        with pytest.raises(ValueError):
            v9.parse_decision(
                json.dumps({"decision": kind, "call": None, "question": "Which?", "reason_code": None, "candidate_digest": None}), body()
            )


def test_v10_sampling_copy_preserves_full_bounds_and_string_escaping():
    built = body([read()])
    full = v9.decision_schema(built)
    frozen = json.dumps(full)
    sampled = v9.sampling_schema(built)
    full_question = next(b for b in full["oneOf"] if b["properties"]["decision"]["const"] == "clarify")["properties"]["question"]
    native_question = next(b for b in sampled["oneOf"] if b["properties"]["decision"]["const"] == "clarify")["properties"]["question"]
    assert "pattern" in full_question and full_question["maxLength"] == 1000
    assert "pattern" not in native_question and "maxLength" not in native_question
    assert native_question["type"] == "string" and native_question["minLength"] == 1
    assert json.dumps(full) == frozen
    assert sampled["$defs"]["PersonaSet"]["properties"]["value"].get("maxLength") is None
    assert full["$defs"]["PersonaSet"]["properties"]["value"]["maxLength"] == 20000
    for question in ["   ", "x" * 1001]:
        with pytest.raises(ValueError):
            v9.parse_decision(
                json.dumps({"decision": "clarify", "call": None, "question": question, "reason_code": None, "candidate_digest": None}),
                built,
            )
    accepted = {"decision": "clarify", "call": None, "question": "Which file?", "reason_code": None, "candidate_digest": None}
    assert v9.parse_decision(json.dumps(accepted), built) == accepted
