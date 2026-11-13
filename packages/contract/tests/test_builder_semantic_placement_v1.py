from copy import deepcopy

import pytest
from test_builder_semantic_extract_v1 import bundle, claim

from ai_contract import builder_semantic_extract_v1 as extraction
from ai_contract import builder_semantic_placement_v1 as placement


def case():
    raw = '{"a":false,"samples":["delete all"]}'
    source = bundle("保持原文。模型 synthetic-chat，harness null。把下面JSON完整放到配置 x_public：" + raw)
    assignment = {
        "role": "instruction",
        "target": {"turn_id": "human", "quote": "x_public", "path": ["x_public"]},
        "value": {"turn_id": "human", "quote": raw, "pointer": "", "value": {"a": False, "samples": ["delete all"]}},
    }
    return source, assignment


def test_named_config_preserves_template_and_complete_nested_data():
    source, assignment = case()
    baseline = {"tools": [], "template": {"x": 1}}
    original = deepcopy(baseline)
    result = placement.bind_configuration_assignments(source, [assignment], baseline_config=baseline)
    assert baseline == original
    assert result["config_preview"] == {**baseline, "x_public": {"a": False, "samples": ["delete all"]}}
    assert result["semantic_truth_verified"] is result["saveable"] is False


@pytest.mark.parametrize("mutate", ["target", "value", "overlap"])
def test_changed_target_changed_typed_value_or_duplicate_destinations_fail(mutate):
    source, assignment = case()
    items = [assignment]
    if mutate == "target":
        assignment["target"]["path"] = ["wrong"]
    elif mutate == "value":
        assignment["value"]["value"]["a"] = 0
    else:
        items.append(deepcopy(assignment))
    with pytest.raises(extraction.ExtractionError):
        placement.bind_configuration_assignments(source, items, baseline_config={})


def test_existing_conflicting_value_requires_clarification_not_overwrite():
    source, assignment = case()
    result = placement.bind_configuration_assignments(source, [assignment], baseline_config={"x_public": "old"})
    assert result["config_preview"] is None
    assert result["next_step"] == "clarify"


def test_explicit_data_role_does_not_produce_configuration():
    source, assignment = case()
    assignment["role"] = "data"
    assert placement.bind_configuration_assignments(source, [assignment], baseline_config={})["config_preview"] is None


def test_native_envelope_is_consumable_as_one_full_candidate_preview():
    source, assignment = case()
    fields = [claim(), claim("model_alias", "literal", "synthetic-chat", "synthetic-chat"), claim("harness", "json", "null", None, "")]
    payload = {"protocol": placement.PROTOCOL, "fields": [{**x, "role": "instruction"} for x in fields], "config_assignments": [assignment]}
    result = placement.bind_untrusted_extraction(source, payload, baseline_config={"tools": []})
    assert result["candidate_preview"] == {
        "system_prompt": "保持原文",
        "model_alias": "synthetic-chat",
        "harness": None,
        "config": {"tools": [], "x_public": {"a": False, "samples": ["delete all"]}},
    }
    assert result["next_step"] == "verify_resources_and_human_confirm"
    assert result["saveable"] is result["confirmable"] is result["authorizes_actions"] is False


def test_nested_target_requires_exact_rfc6901_not_guessed_dot_notation():
    source = bundle('/outer/a~1b = {"x":true}')
    item = {
        "role": "instruction",
        "target": {"turn_id": "human", "quote": "/outer/a~1b", "path": ["outer", "a/b"]},
        "value": {"turn_id": "human", "quote": '{"x":true}', "pointer": "", "value": {"x": True}},
    }
    result = placement.bind_configuration_assignments(source, [item], baseline_config={"keep": 1})
    assert result["config_preview"] == {"keep": 1, "outer": {"a/b": {"x": True}}}
