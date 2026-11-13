"""Independent V11 observed-clarification gate contracts; no native invocation."""

import json
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from runtime.execution import builder_model14
from runtime.execution import builder_tool_decision_v10 as previous
from runtime.execution import builder_tool_decision_v11 as decision


def request():
    return {"message": "Configure the requested helper.", "history": [], "baseline": None, "capabilities": None}


def read():
    return {"tool_name": "read_current_draft", "result": {"baseline": None}}


def body(observations=None, original=None):
    observations = [] if observations is None else observations
    return decision.build_input(original or request(), observations, step=len(observations), remaining_tokens=20000, remaining_seconds=900)


def directory(name, status="no_verified_matches"):
    if name == "discover_rag" and status == "selection_required":
        result = {
            "protocol": "managed-builder-rag-selection-required-v1",
            "status": status,
            "items": [],
            "complete": False,
            "selection_is_authorization": False,
            "reason_code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
        }
    elif name == "discover_rag":
        result = {
            "protocol": "builder-rag-planning-context-v1",
            "status": status,
            "items": [],
            "complete": False,
            "selection_is_authorization": False,
        }
        result["context_digest"] = decision.digest(result)
    else:
        result = {
            "status": status,
            "items": [{"id": "tool-id", "name": "ticket.search"}] if name == "discover_tools" and status == "verified_matches" else [],
        }
    return {"tool_name": name, "result": result}


def clarification(code):
    return {
        "decision": "clarify",
        "call": None,
        "question": "Which authorized option should be used?",
        "reason_code": code,
        "candidate_digest": None,
    }


def kinds(built):
    return {b["properties"]["decision"]["const"] for b in decision.decision_schema(built)["oneOf"]}


def test_initial_read_mandatory_and_read_alone_does_not_claim_missing_catalog():
    assert kinds(body()) == {"tool_call"}
    assert kinds(body([read()])) == {"tool_call", "refuse"}
    assert decision.clarification_reasons(body([read()])) == []
    for code in [None, "OBSERVED_MODELS_NO_MATCH", "OBSERVED_RAG_NO_MATCH"]:
        with pytest.raises(decision.DecisionError):
            decision.parse_decision(json.dumps(clarification(code)), body([read()]))


@pytest.mark.parametrize("name,prefix", [("discover_tools", "TOOLS"), ("discover_models", "MODELS"), ("discover_rag", "RAG")])
@pytest.mark.parametrize(
    "status,suffix", [("no_verified_matches", "NO_MATCH"), ("unavailable", "UNAVAILABLE"), ("unsupported", "UNSUPPORTED")]
)
def test_actual_catalog_only_enables_corresponding_observed_reason(name, prefix, status, suffix):
    built = body([read(), directory(name, status)])
    code = f"OBSERVED_{prefix}_{suffix}"
    assert decision.clarification_reasons(built) == [code]
    assert decision.parse_decision(json.dumps(clarification(code)), built)["reason_code"] == code
    other = "OBSERVED_RAG_NO_MATCH" if prefix != "RAG" else "OBSERVED_MODELS_NO_MATCH"
    with pytest.raises(decision.DecisionError):
        decision.parse_decision(json.dumps(clarification(other)), built)


def test_verified_options_are_not_no_match_and_latest_actual_result_wins():
    built = body([read(), directory("discover_tools"), directory("discover_tools", "verified_matches")])
    assert decision.clarification_reasons(built) == ["OBSERVED_TOOLS_OPTIONS_NEED_INPUT"]
    decision.parse_decision(json.dumps(clarification("OBSERVED_TOOLS_OPTIONS_NEED_INPUT")), built)
    with pytest.raises(decision.DecisionError):
        decision.parse_decision(json.dumps(clarification("OBSERVED_TOOLS_NO_MATCH")), built)


def test_actual_rag_ambiguity_has_selection_reason_and_no_profile_or_authority():
    built = body([read(), directory("discover_rag", "selection_required")])
    assert decision.clarification_reasons(built) == ["OBSERVED_RAG_SELECTION_REQUIRED"]
    assert decision.observed_body(built.plan_input, built.observations).capabilities.rag_profiles.items == []
    view = decision.prompt_view(built)
    assert view["request"]["capabilities"]["rag_profiles"]["status"] == "selection_required"
    assert view["request"]["capabilities"]["rag_profiles"]["observation_state"] == "observed"


def test_only_verified_compile_rejection_enables_rejection_reason():
    rejected = {
        "tool_name": "propose_intent",
        "result": {
            "candidate_rejected": True,
            "candidate": None,
            "reason_code": decision.CandidateRejected.code,
            "confirmable": False,
            "executes_actions": False,
        },
    }
    built = body([read(), rejected])
    assert decision.clarification_reasons(built) == ["OBSERVED_CANDIDATE_REJECTED"]
    decision.parse_decision(json.dumps(clarification("OBSERVED_CANDIDATE_REJECTED")), built)
    rejected["result"]["confirmable"] = True
    with pytest.raises(decision.DecisionError):
        decision.clarification_reasons(body([read(), rejected]))


def test_unobserved_projection_is_explicit_without_changing_compiler_or_original_body():
    original = request()
    original["message"] += " preserve user text " * 50
    original["history"] = [{"role": "user", "content": "Previous user data."}, {"role": "assistant", "content": "Previous response data."}]
    built = body([read(), directory("discover_tools")], original)
    full_before = built.model_dump(mode="json")
    view = decision.prompt_view(built)
    caps = view["request"]["capabilities"]
    assert caps["tools"]["status"] == "no_verified_matches" and caps["tools"]["observation_state"] == "observed"
    for key in ["models", "rag_profiles"]:
        assert caps[key]["status"] == "unobserved" and caps[key]["observation_state"] == "unobserved"
    assert view["directory_observations"] == {"tools": "observed", "models": "unobserved", "rag_profiles": "unobserved"}
    assert view["request"]["message"] == original["message"]
    assert view["request"]["history"] == original["history"]
    assert view["request"]["baseline"] is None
    assert built.model_dump(mode="json") == full_before
    old_body = previous.build_input(original, [read(), directory("discover_tools")], step=2, remaining_tokens=20000, remaining_seconds=900)
    assert previous.observed_body(old_body.plan_input, old_body.observations).model_dump(mode="json") == (
        decision.observed_body(built.plan_input, built.observations).model_dump(mode="json")
    )
    for projected in [view["request"], view]:
        copied = deepcopy(projected)
        claimed = copied.pop("projection_digest")
        assert claimed == decision.digest(copied)


@pytest.mark.parametrize("question", ["   ", "x" * 1001])
def test_sampling_copy_never_relaxes_full_question_semantics(question):
    built = body([read(), directory("discover_models")])
    native = clarification("OBSERVED_MODELS_NO_MATCH")
    native["question"] = question
    with pytest.raises(decision.DecisionError):
        decision.parse_decision(json.dumps(native), built)
    sampled = decision.sampling_schema(built)
    question_schema = next(b for b in sampled["oneOf"] if b["properties"]["decision"]["const"] == "clarify")["properties"]["question"]
    assert "pattern" not in question_schema and "maxLength" not in question_schema


def test_propose_and_finish_keep_same_compiler_authority_contract():
    from test_builder_declarative_v6_integration import intent

    built = body([read()])
    native = intent()
    draft, evidence = decision.compile_observed_intent(native, built.plan_input, built.observations)
    old_draft, _ = previous.compile_observed_intent(native, request(), [read()])
    assert draft.model_dump(mode="json") == old_draft.model_dump(mode="json")
    assert evidence["model_intent"] == native and "model_operations" not in evidence
    candidate = draft.draft.model_dump(mode="json")
    observed = [
        read(),
        {
            "tool_name": "propose_intent",
            "result": {
                "candidate": candidate,
                "candidate_digest": decision.digest(candidate),
                "confirmable": False,
                "executes_actions": False,
            },
        },
    ]
    finish = {"decision": "finish", "call": None, "question": None, "reason_code": None, "candidate_digest": decision.digest(candidate)}
    assert decision.parse_decision(json.dumps(finish), body(observed)) == finish


def test_substituted_native_keeps_grounded_reason_and_dual_schema_evidence(monkeypatch, tmp_path):
    built = body([read(), directory("discover_models")])
    spec = builder_model14.manifest()
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", decision.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", builder_model14.MODEL)
    monkeypatch.setattr(builder_model14, "verify", lambda: spec)
    monkeypatch.setattr(builder_model14, "root", lambda: tmp_path)
    monkeypatch.setattr(decision.engine, "_inference_slot", nullcontext)
    monkeypatch.setattr(decision.engine, "_snapshot", lambda source, dest, spec: dest.mkdir())
    calls = []
    native = clarification("OBSERVED_MODELS_NO_MATCH")

    def substitute(argv, env):
        calls.append(argv)
        if "--ids" in argv:
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        schema = json.loads(Path(argv[argv.index("--json-schema-file") + 1]).read_text())
        Draft202012Validator(schema).validate(native)
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(native), stderr="prompt eval time = 1 ms / 3 tokens\neval time = 1 ms / 20 runs"
        )

    monkeypatch.setattr(decision.engine, "_run", substitute)
    result = decision.generate_decision(built)
    assert len(calls) == 2  # substituted tokenizer and one substituted inference, zero native engines
    assert result["reason_code"] == native["reason_code"]
    evidence = result["evidence"]
    assert evidence["planning_policy"] == decision.POLICY
    assert evidence["schema_sha256"] == evidence["sampling_schema_sha256"]
    assert evidence["validation_schema_sha256"] != evidence["sampling_schema_sha256"]
    assert evidence["postprocessing_repair"] is False and evidence["model_decision"] == native
