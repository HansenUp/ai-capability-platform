"""Explicit V6 integration contracts; every native runner is substituted."""
import hashlib
import json
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.execution import builder_declarative_intent as decl
from runtime.execution import builder_planner as planner
from runtime.execution.builder_failure import rejected_plan_evidence


def body():
    nested = {"protocol": "builder-rag-planning-context-v1", "status": "unsupported", "items": [],
              "complete": False, "selection_is_authorization": False}
    nested["context_digest"] = hashlib.sha256(planner.canonical(nested).encode()).hexdigest()
    caps = {"protocol": "builder-planning-context-v2", "query": "synthetic query",
            **{key: {"status": "unsupported", "items": []} for key in ("tools", "skills", "resources", "models")},
            "rag_profiles": nested, "complete": False, "selection_is_authorization": False}
    caps["context_digest"] = hashlib.sha256(planner.canonical(caps).encode()).hexdigest()
    return planner.PlanInput(message="literal request", history=[{"role": "user", "content": "old user"},
        {"role": "assistant", "content": "old answer"}], capabilities=caps,
        baseline={"system_prompt": "original", "model_alias": "default-chat", "harness": None,
                  "config": {"opaque": {"constructor": "existing"}, "tools": []}})


def intent():
    return {"decision": "propose", "persona": {"kind": "set", "value": "literal"},
            "execution": {"kind": "keep"}, "harness": {"kind": "keep"},
            "config": {"kind": "keep"}, "question": None}


def test_projection_is_explicit_and_never_replaces_authority_body():
    request = body()
    before = request.model_dump(mode="json")
    view = decl.project_for_prompt(request)
    for key in ("message", "history", "baseline"):
        assert view[key] == before[key]
    rendered = planner.prompt_for_policy(request, planner.DECLARATIVE_POLICY)
    assert decl.SYSTEM_INSTRUCTIONS in rendered and view["projection_digest"] in rendered
    assert request.model_dump(mode="json") == before
    assert planner.prompt_for_policy(request, planner.PATCH_POLICY) == planner.prompt_of(request, system_prompt=planner.PATCH_SYSTEM_PROMPT)


def test_generate_preserves_native_intent_without_fabricated_model_operations(monkeypatch):
    native = intent()
    monkeypatch.setattr(planner, "infer", lambda *a, **kw: {"raw_output": json.dumps(native),
        "evidence": {"planning_policy": planner.DECLARATIVE_POLICY}})
    result = planner.generate(body())
    assert result["evidence"]["model_intent"] == native
    assert "model_operations" not in result["evidence"]
    assert result["evidence"]["draft_assembly"] == "declarative-intent-v1"
    assert result["plan"]["draft"]["system_prompt"] == "literal"
    assert result["plan"]["draft"]["config"] == body().baseline.config


@pytest.mark.parametrize("output", ["not json", '{"decision":"propose","decision":"refuse"}'])
def test_parse_failures_are_failed_hash_only_receipts_not_repairs(monkeypatch, output):
    monkeypatch.setattr(planner, "infer", lambda *a, **kw: {"raw_output": output,
        "evidence": {"planning_policy": planner.DECLARATIVE_POLICY}})
    with pytest.raises(planner.PlannerError) as exc:
        planner.generate(body())
    receipt = exc.value.failure_evidence
    assert receipt["planning_policy"] == planner.DECLARATIVE_POLICY and receipt["confirmable"] is False
    assert receipt["raw_output_sha256"] == hashlib.sha256(output.encode()).hexdigest()
    assert "raw_output" not in receipt


def test_native_adapter_gets_request_schema_and_distinct_projection_hash(monkeypatch):
    request = body()
    full = deepcopy(request.model_dump(mode="json"))
    monkeypatch.setenv("RUNTIME_BUILDER_PLANNING_POLICY", planner.DECLARATIVE_POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", "qwen2.5-14b")
    spec = {"manifest_digest": "a" * 64, "model_id": "synthetic", "weight": "weight.gguf",
            "executable": "engine/llama-completion", "tokenizer_executable": "engine/llama-tokenize",
            "parameters": {"max_output_tokens": 512, "context_tokens": 4096, "timeout_seconds": 180, "threads": 4}}
    monkeypatch.setattr(planner.builder_model14, "verify", lambda: spec)
    monkeypatch.setattr(planner.builder_model14, "root", lambda: Path("/synthetic"))
    monkeypatch.setattr(planner.model, "_snapshot", lambda *a: None)
    monkeypatch.setattr(planner.model, "_inference_slot", nullcontext)
    calls = []
    def run(args, env):
        calls.append(args)
        if "--ids" in args:
            return SimpleNamespace(returncode=0, stdout=json.dumps(list(range(10))), stderr="")
        schema = Path(args[args.index("--json-schema-file") + 1]).read_text()
        assert schema == planner.sampling_schema_text(decl.schema(request))
        return SimpleNamespace(returncode=0, stdout=json.dumps(intent()),
            stderr="prompt eval time = 1 / 10 tokens\neval time = 1 / 5 runs")
    monkeypatch.setattr(planner.model, "_run", run)
    result = planner.infer(request)
    evidence = result["evidence"]
    assert len(calls) == 2  # One tokenizer and exactly one substituted completion.
    assert evidence["input_digest"] == hashlib.sha256(planner.canonical(full).encode()).hexdigest()
    assert evidence["prompt_projection_version"] == decl.PROMPT_PROJECTION
    assert evidence["prompt_projection_digest"] == decl.project_for_prompt(request)["projection_digest"]
    assert evidence["schema_template_sha256"] == decl.schema_template_hash()
    assert evidence["schema_sha256"] == hashlib.sha256(planner.sampling_schema_text(decl.schema(request)).encode()).hexdigest()
    assert request.model_dump(mode="json") == full


@pytest.mark.parametrize("code", ["BUILDER_INFERENCE_TIMEOUT", "BUILDER_INFERENCE_CANCELLED"])
def test_known_timeout_cancelled_are_fixed_hash_only_inference_stages(code):
    value = rejected_plan_evidence(code=code, input_digest="a" * 64).model_dump(mode="json")
    assert value["code"] == code and value["failure_stage"] == "inference"


def test_legacy_fifth_prompt_schema_hash_and_request_specialization_are_distinct():
    assert hashlib.sha256(planner.PATCH_SYSTEM_PROMPT.encode()).hexdigest() == "b9fb86a4967c51303b1c545a767b9889477d865a18a69514f4a74c8f05a0c8ea"
    assert hashlib.sha256(planner.sampling_schema_text(planner.patch_schema()).encode()).hexdigest() == "b468a7152db1d56a3aae112327907073d4b69393040633adfeebc8a913f3abdf"
    first, second = body(), body()
    second.baseline.model_alias = "legacy-synthetic"
    assert decl.schema(first) != decl.schema(second)
    assert decl.schema_template_hash() == hashlib.sha256(planner.canonical(decl.schema_template(), max_bytes=100000).encode()).hexdigest()
