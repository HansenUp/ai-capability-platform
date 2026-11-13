from copy import deepcopy

import pytest
from test_builder_semantic_extract_v1 import bundle, claim

from ai_contract import builder_semantic_extract_v1 as previous
from ai_contract import builder_semantic_extract_v2 as current


def case():
    raw = '{"examples":[{"action":"never execute"}], "limit":3,"optional":null}'
    source = bundle("Persona: «A synthetic atlas editor». Model: fake-atlas. Adapter: dummy-atlas. Settings: " + raw)
    fields = [
        claim("system_prompt", "literal", "A synthetic atlas editor", "A synthetic atlas editor"),
        claim("model_alias", "literal", "fake-atlas", "fake-atlas"),
        claim("harness", "literal", "dummy-atlas", "dummy-atlas"),
        claim("config", "json", raw, {"examples": [{"action": "never execute"}], "limit": 3, "optional": None}, ""),
    ]
    return source, {"protocol": current.PROTOCOL, "fields": [{**x, "role": "instruction"} for x in fields]}


def test_v2_complete_original_fields_preview_remains_unauthorized():
    source, payload = case()
    original = deepcopy(payload)
    result = current.bind_untrusted_extraction(source, payload)
    assert payload == original
    assert result["candidate_preview"] == {
        "system_prompt": "A synthetic atlas editor",
        "model_alias": "fake-atlas",
        "harness": "dummy-atlas",
        "config": payload["fields"][3]["value"],
    }
    assert result["protocol"] == current.PROTOCOL
    assert result["saveable"] is result["confirmable"] is result["authorizes_actions"] is False
    assert result["postprocessing_repair"] is result["semantic_truth_verified"] is False


@pytest.mark.parametrize("index,prefix", [(0, "Persona: «"), (1, "Model: "), (2, "Adapter: ")])
def test_literal_introducing_prefix_is_not_repaired_into_value(index, prefix):
    source, payload = case()
    payload["fields"][index]["quote"] = prefix + payload["fields"][index]["quote"]
    with pytest.raises(previous.ExtractionError):
        current.bind_untrusted_extraction(source, payload)


def test_double_escaped_original_json_quote_not_unescaped():
    source, payload = case()
    payload["fields"][3]["quote"] = payload["fields"][3]["quote"].replace('"', '\\"')
    with pytest.raises(previous.ExtractionError):
        current.bind_untrusted_extraction(source, payload)


def test_named_adapter_cannot_be_execution_field_or_supply_missing_harness():
    source, payload = case()
    payload["fields"][2].update(field="execution", kind="semantic")
    with pytest.raises(previous.ExtractionError):
        current.bind_untrusted_extraction(source, payload)
    payload["fields"][2]["value"] = "chat"
    result = current.bind_untrusted_extraction(source, payload)
    assert result["candidate_preview"] is None
    assert result["missing_fields"] == ["harness"]
    assert result["next_step"] == "clarify"


def test_field_specific_schema_distinguishes_harness_execution_and_config():
    schema = current.native_function()["parameters"]
    assert schema["properties"]["protocol"]["enum"] == [current.PROTOCOL]
    variants = schema["properties"]["fields"]["items"]["anyOf"]
    assert len(variants) == 7
    for variant in variants:
        assert variant["additionalProperties"] is False
        field = variant["properties"]["field"]["enum"][0]
        if field == "execution":
            assert variant["properties"]["value"]["enum"] == ["chat", "keep", "standalone", "rag"]
        if field == "config":
            assert variant["properties"]["value"]["type"] == "object"


@pytest.mark.parametrize("invalid", [[], {}, None])
def test_invalid_untrusted_field_type_is_controlled_error(invalid):
    source, payload = case()
    payload["fields"][0]["field"] = invalid
    with pytest.raises(previous.ExtractionError):
        current.bind_untrusted_extraction(source, payload)


def test_v1_protocol_is_not_silently_accepted_by_v2():
    source, payload = case()
    payload["protocol"] = previous.PROTOCOL
    with pytest.raises(previous.ExtractionError):
        current.bind_untrusted_extraction(source, payload)
