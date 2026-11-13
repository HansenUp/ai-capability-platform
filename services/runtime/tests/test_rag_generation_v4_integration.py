"""Actual four-way config/metering dispatch; no native or tokenizer invocation."""

from dataclasses import replace

import pytest
from pydantic import ValidationError
from test_rag_generation_v2 import result as v2_result
from test_rag_generation_v2_integration import fixed_reference

from runtime.rag import generation, generation_policy, generation_v2, generation_v3, generation_v4
from runtime.rag.retrieval import GenerationConfig, GenerationConfigV2, GenerationConfigV3, GenerationConfigV4, RagConfig, RagError


@pytest.mark.parametrize(
    "version,module,expected",
    [
        (1, generation, GenerationConfig),
        (2, generation_v2, GenerationConfigV2),
        (3, generation_v3, GenerationConfigV3),
        (4, generation_v4, GenerationConfigV4),
    ],
)
def test_actual_four_way_union_dispatch_dump_and_complete(monkeypatch, version, module, expected):
    value = fixed_reference(2 if version > 1 else 1)
    if version > 1:
        value["generation"]["policy"] = module.POLICY
    ref = RagConfig.model_validate(value)
    assert type(ref.generation) is expected and generation_policy.module_for(ref) is module
    assert ref.model_dump(mode="json") == value
    assert RagConfig.model_validate_json(ref.model_dump_json()).model_dump(mode="json") == value
    assert generation_policy.schema_for(ref) == module.SCHEMA and generation_policy.is_generated_schema(module.SCHEMA)
    retrieved = replace(v2_result(), reference=ref)
    if version > 1:
        assert "".join(x for _, x in generation_policy.metering_parts(retrieved, "query", "persona")) == module.prompt_for(
            retrieved, "query", "persona"
        )
    monkeypatch.setattr(module, "validate_reference", lambda actual: {"selected": version})
    assert generation_policy.validate_reference(ref) == {"selected": version}


@pytest.mark.parametrize("selector", [None, False, 4, "bounded-cited-chat-json-v4", "unknown"])
def test_four_way_unknown_null_policy_still_no_fallback(selector):
    value = fixed_reference(2)
    value["generation"]["policy"] = selector
    with pytest.raises(ValidationError):
        RagConfig.model_validate(value)


async def test_v4_real_dispatch_calls_only_actual_v4_complete(monkeypatch):
    value = fixed_reference(2)
    value["generation"]["policy"] = generation_v4.POLICY
    ref = RagConfig.model_validate(value)
    retrieved = replace(v2_result(), reference=ref)

    async def selected(actual, query, persona):
        assert actual is retrieved and query == "q" and persona == "p"
        return actual

    monkeypatch.setattr(generation_v4, "complete", selected)
    assert await generation_policy.complete(retrieved, "q", "p") is retrieved
    wrong = ref.generation.model_copy(update={"policy": generation_v3.POLICY})
    with pytest.raises(RagError):
        generation_policy.module_for(ref.model_copy(update={"generation": wrong}))
