"""Actual shared V1/V2 config/dispatch contract; pure fake generation, 0LLM."""

import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from test_rag_generation_v2 import fake_native, result

from runtime.rag import generation as v1
from runtime.rag import generation_policy as policy
from runtime.rag import generation_v2 as v2
from runtime.rag import generative_model as model_v1
from runtime.rag import generative_model_v2 as model_v2
from runtime.rag.retrieval import GenerationConfig, GenerationConfigV2, RagConfig, RagError, digest


def fixed_reference(version=1):
    value = {
        "document_id": "00000000-0000-4000-8000-000000000001",
        "version": "1",
        "sha256": "a" * 64,
        "top_k": 3,
        "search": {
            "mode": "hybrid",
            "vector_index_digest": "b" * 64,
            "rerank": True,
            "neural": {"embedding_digest": "c" * 64, "reranker_digest": "d" * 64},
        },
        "generation": {"model_digest": "e" * 64},
    }
    if version == 2:
        value["generation"]["policy"] = v2.POLICY
    return value


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def test_actual_union_old_dump_bytes_have_no_new_defaults_and_v2_required_policy_survives():
    legacy = fixed_reference()
    new = fixed_reference(2)
    old = RagConfig.model_validate(legacy)
    v2ref = RagConfig.model_validate(new)
    assert type(old.generation) is GenerationConfig and type(v2ref.generation) is GenerationConfigV2
    assert canonical(old.model_dump(mode="json")).encode() == canonical(legacy).encode()
    assert canonical(v2ref.model_dump(mode="json")).encode() == canonical(new).encode()
    assert "policy" not in old.generation.model_dump(mode="json")
    assert RagConfig.model_validate_json(v2ref.model_dump_json()).generation.policy == v2.POLICY
    assert RagConfig.model_validate_json(old.model_dump_json()).generation.model_dump(mode="json") == legacy["generation"]


@pytest.mark.parametrize("selector", [None, "", "bounded-cited-chat-json-v999", 1, False])
def test_unknown_null_or_wrong_type_selector_never_falls_back_to_legacy(selector):
    value = fixed_reference(2)
    value["generation"]["policy"] = selector
    with pytest.raises(ValidationError):
        RagConfig.model_validate(value)


def test_null_generation_and_explicit_null_evaluation_keep_old_fail_closed_behavior():
    for key in ["generation", "evaluation"]:
        value = fixed_reference(2)
        if key == "generation":
            value[key] = None
        else:
            value["generation"][key] = None
        with pytest.raises(ValidationError):
            RagConfig.model_validate(value)
    with pytest.raises(ValidationError):
        GenerationConfigV2(model_digest="e" * 64)


def test_real_module_schema_dispatch_and_unknown_object_fail_closed():
    old = RagConfig.model_validate(fixed_reference())
    new = RagConfig.model_validate(fixed_reference(2))
    assert policy.module_for(old) is v1 and policy.module_for(new) is v2
    assert policy.schema_for(old) == v1.SCHEMA and policy.schema_for(new) == v2.SCHEMA
    assert policy.is_generated_schema(v1.SCHEMA) and policy.is_generated_schema(v2.SCHEMA)
    assert not policy.is_generated_schema("local-generative-rag-v999")
    with pytest.raises(RagError):
        policy.module_for(new.model_copy(update={"generation": SimpleNamespace(policy=v2.POLICY)}))
    bad = new.generation.model_copy(update={"policy": "not-a-generation-policy"})
    with pytest.raises(RagError):
        policy.module_for(new.model_copy(update={"generation": bad}))


def test_metering_binds_full_actual_prompt_exactly_once_for_each_version():
    new = result()
    old = replace(new, reference=RagConfig.model_validate(fixed_reference()))
    query = "免费保修多久？"
    persona = "只用简洁句子。"
    newtext = policy.prompt_for(new, query, persona)
    assert newtext == "".join(text for _, text in policy.metering_parts(new, query, persona))
    assert newtext == v2.prompt_for(new, query, persona) and newtext.count("<|im_start|>") == 3
    oldtext = model_v1.render_prompt(v1.prompt_for(old, query, persona))
    assert oldtext == "".join(text for _, text in policy.metering_parts(old, query, persona))
    assert oldtext.count("<|im_start|>") == 3 and "示例：" in oldtext and "示例：" not in newtext
    assert "".join(text for _, text in policy.prompt_parts(new, query, persona)) == newtext


@pytest.mark.asyncio
async def test_actual_dispatch_retains_both_eog_and_preflight_proofs_and_source_binding(monkeypatch):
    source = result()
    query = "免费保修多久？"
    before = deepcopy(source.citations)
    monkeypatch.setattr(v1, "validate_reference", lambda _ref: {"manifest_digest": "e" * 64})

    async def standin(prompt, _digest):
        return fake_native("合成设备保修三十个月。[1]", prompt)

    monkeypatch.setattr(model_v2, "generate_async", standin)
    out = await policy.complete(source, query, "简洁")
    evidence = out.pipeline["generation"]
    assert out.answer == "合成设备保修三十个月。[1]" and source.citations == before
    assert evidence["preflight_input_tokens"] == 80 and evidence["termination_evidence"] == "cli-eog-stdout-v2"
    assert evidence["finish_reason"] == "eos" and evidence["source_binding_sha256"] == v2.source_binding(source)
    assert evidence["schema_sha256"] == evidence["sampling_schema_sha256"] != evidence["validation_schema_sha256"]
    assert evidence["answer_sha256"] == digest(out.answer) and evidence["postprocessing_repair"] is False
    changed = replace(source, citations=[dict(source.citations[0], text="different actual source bytes")])
    assert v2.source_binding(changed) != v2.source_binding(source)


@pytest.mark.asyncio
@pytest.mark.parametrize("key,value", [("termination_evidence", None), ("finish_reason", "length"), ("preflight_input_tokens", 1792)])
async def test_integrated_generation_rejects_missing_finish_or_budget_evidence(monkeypatch, key, value):
    monkeypatch.setattr(v1, "validate_reference", lambda _ref: {"manifest_digest": "e" * 64})

    async def standin(prompt, _digest):
        data = fake_native("合成设备保修三十个月。[1]", prompt)
        data[key] = value
        return data

    monkeypatch.setattr(model_v2, "generate_async", standin)
    with pytest.raises(RagError):
        await policy.complete(result(), "免费保修多久？")
