"""Actual shared three-way schema/dispatch; pure backend protocol, no native."""

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from test_rag_generation_v2 import result
from test_rag_generation_v2_integration import fixed_reference
from test_rag_generation_v3 import fake

from runtime.rag import generation as v1
from runtime.rag import generation_policy as policy
from runtime.rag import generation_v2 as v2
from runtime.rag import generation_v3 as v3
from runtime.rag import generative_model_v3 as backend
from runtime.rag.retrieval import GenerationConfig, GenerationConfigV2, GenerationConfigV3, RagConfig, RagError

GOLDEN = {
    "1": {
        "dump_json": "a360ff2669477283791386e84c8b827a1db42b7d40c61943fa1aa7dc69de6876",
        "prompt": "eddfe853ddc0784091a138565f00e6e97d47ad7d993faebeb09d96217ddce331",
        "metering": "a18bc1e220b33c56c00a9b7af858b6847366ba08bd79a4ab045df9eaaef77b8d",
    },
    "2": {
        "dump_json": "1b287da5b5ee8f76a6ff8d45a1f81b87657408c0bf750f1bd246055da6536270",
        "prompt": "dcc60b86bff928aada5a67a310fe92c650c51d93f7dcf397e8d2f075fe46220f",
        "metering": "85b8268bb062a8fe36631bb1865d021b337671ae158c858c52fc2df455eb1c40",
    },
}


def reference(version):
    value = fixed_reference(2 if version > 1 else 1)
    if version == 3:
        value["generation"]["policy"] = v3.POLICY
    return RagConfig.model_validate(value)


def source(version=3, count=1):
    value = replace(result(), reference=reference(version))
    if count == 0:
        return replace(value, citations=[], answer="未找到相关资料。")
    return replace(value, citations=[deepcopy(value.citations[0]) for _ in range(count)])


@pytest.mark.parametrize("version,expected", [(1, GenerationConfig), (2, GenerationConfigV2), (3, GenerationConfigV3)])
def test_strict_union_actual_type_roundtrip_and_policy_preserved(version, expected):
    value = reference(version)
    assert type(value.generation) is expected
    dumped = value.model_dump(mode="json")
    assert RagConfig.model_validate_json(value.model_dump_json()).model_dump(mode="json") == dumped
    if version == 1:
        assert "policy" not in dumped["generation"]
    else:
        assert dumped["generation"]["policy"] == [None, None, v2.POLICY, v3.POLICY][version]


@pytest.mark.parametrize("version", [1, 2])
def test_old_dump_prompt_and_metering_exact_before_change_golden(version):
    value = source(version)
    ref = value.reference
    actual = {
        "dump_json": ref.model_dump_json(),
        "prompt": policy.prompt_for(value, "免费保修多久？", "短句"),
        "metering": policy.metering_parts(value, "免费保修多久？", "短句"),
    }
    for key, value in actual.items():
        assert (
            hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest() == GOLDEN[str(version)][key]
        )


@pytest.mark.parametrize("selector", [None, "", "bounded-cited-chat-json-v4", False, 3])
def test_unknown_explicit_policy_never_falls_back(selector):
    value = fixed_reference(2)
    value["generation"]["policy"] = selector
    with pytest.raises(ValidationError):
        RagConfig.model_validate(value)


def test_v3_required_literal_null_and_extra_fields_remain_rejected():
    with pytest.raises(ValidationError):
        GenerationConfigV3(model_digest="e" * 64)
    for bad in [
        None,
        {"model_digest": "e" * 64, "policy": v3.POLICY, "evaluation": None},
        {"model_digest": "e" * 64, "policy": v3.POLICY, "actor": "override"},
    ]:
        value = fixed_reference(2)
        value["generation"] = bad
        with pytest.raises(ValidationError):
            RagConfig.model_validate(value)


@pytest.mark.parametrize("version,module", [(1, v1), (2, v2), (3, v3)])
async def test_validate_complete_and_schema_dispatch_only_selected_actual_module(monkeypatch, version, module):
    ref = reference(version)
    retrieved = source(version)
    assert policy.module_for(ref) is module and policy.schema_for(ref) == module.SCHEMA
    assert policy.is_generated_schema(module.SCHEMA)
    monkeypatch.setattr(module, "validate_reference", lambda value: {"actual_module": module.__name__})
    assert policy.validate_reference(ref) == {"actual_module": module.__name__}

    async def complete(value, query, persona):
        assert value is retrieved and query == "q" and persona == "p"
        return value

    monkeypatch.setattr(module, "complete", complete)
    assert await policy.complete(retrieved, "q", "p") is retrieved


def test_unknown_model_object_and_tampered_known_policy_fail_closed():
    ref = reference(3)
    for value in [SimpleNamespace(policy=v3.POLICY), ref.generation.model_copy(update={"policy": v2.POLICY})]:
        with pytest.raises(RagError):
            policy.module_for(ref.model_copy(update={"generation": value}))
    assert policy.is_generated_schema("local-generative-rag-v6")
    assert not policy.is_generated_schema("local-generative-rag-v999")


def test_v3_complete_prompt_metering_is_not_wrapped_twice():
    retrieved = source()
    prompt = policy.prompt_for(retrieved, "q", "p")
    assert prompt == v3.prompt_for(retrieved, "q", "p")
    assert prompt == "".join(value for _, value in policy.prompt_parts(retrieved, "q", "p"))
    assert prompt == "".join(value for _, value in policy.metering_parts(retrieved, "q", "p"))
    assert prompt.count("<|im_start|>") == 3 and prompt.count("<|im_end|>") == 2


@pytest.mark.parametrize("count", [1, 2, 3])
async def test_actual_v3_dispatch_passes_real_count_and_source_binding(monkeypatch, count):
    retrieved = source(count=count)
    seen = []
    monkeypatch.setattr(v1, "validate_reference", lambda ref: {"manifest_digest": "e" * 64})

    async def generate(prompt, digest, *, source_count, source_binding_sha256):
        seen.append((source_count, source_binding_sha256))
        return fake("合成事实[" + str(count) + "]", prompt, count) | {"source_binding_sha256": source_binding_sha256}

    monkeypatch.setattr(backend, "generate_async", generate)
    completed = await policy.complete(retrieved, "免费保修多久？")
    evidence = completed.pipeline["generation"]
    assert seen == [(count, v3.source_binding(retrieved))]
    assert evidence["source_count"] == count and evidence["allowed_citation_refs"] == list(range(1, count + 1))
    assert completed.pipeline["schema"] == "local-generative-rag-v6"


async def test_v3_no_match_dispatch_never_samples(monkeypatch):
    monkeypatch.setattr(v1, "validate_reference", lambda ref: {"manifest_digest": "e" * 64})

    async def forbidden(*args, **kwargs):
        pytest.fail("no source must not sample")

    monkeypatch.setattr(backend, "generate_async", forbidden)
    completed = await policy.complete(source(count=0), "免费保修多久？")
    assert completed.pipeline["generation"]["status"] == "no_match"
    assert "sampling_grammar_sha256" not in completed.pipeline["generation"]
