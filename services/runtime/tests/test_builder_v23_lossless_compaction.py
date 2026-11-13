"""Equivalent signature compression, never pruning dynamic JSON objects."""
import json
from copy import deepcopy

from jsonschema import Draft202012Validator
from test_builder_tool_decision_v13 import read, request
from test_builder_tool_decision_v18 import target14

from runtime.execution import builder_qwen_tool_protocol_compact_v23 as p
from runtime.execution import builder_qwen_tool_protocol_revision as before
from runtime.execution import builder_tool_decision_v23 as v


def test_annotation_positions_do_not_delete_property_names_or_const_objects():
    literal = {"title": "opaque", "default": [None, False], "examples": {"title": "keep"}}
    source = {"title": "annotation", "default": {}, "properties": {
        "title": {"type": "string", "title": "annotation"},
        "default": {"const": literal}, "examples": {"enum": [literal]}}, "additionalProperties": False}
    result = p.signature_schema(source)
    assert "title" not in result and "default" not in result
    assert result["properties"]["title"] == {"type": "string"}
    assert result["properties"]["default"]["const"] == literal
    assert result["properties"]["examples"]["enum"] == [literal]


def test_private_reference_rename_and_singleton_inline_preserve_validation():
    source = {"$ref": "#/$defs/Root", "$defs": {
        "Root": {"type": "object", "properties": {"title": {"$ref": "#/$defs/Value"}},
                 "required": ["title"], "additionalProperties": False},
        "Value": {"type": "string", "enum": ["literal"]}}}
    compact = p.inline_signature_single_refs(p.rename_signature_defs(p.signature_schema(source)))
    for value in [{"title": "literal"}, {"title": "wrong"}, {"other": "literal"}, None, {}]:
        assert Draft202012Validator(source).is_valid(value) == Draft202012Validator(compact).is_valid(value)


def test_observed_rag_bounds_and_every_dynamic_value_remain_complete():
    request_value = request()
    request_value["message"] = 'Keep literal fields title/default/examples; exact types.'
    obs = [read(), target14()]
    trajectory = [{"call_id": str(i+1)*32, "tool_name": x["tool_name"],
                   "arguments": {} if i == 0 else {"query": "generic.txt", "generation": "structured_14b_v4"},
                   "result": x["result"], "request_seq": 6+7*i, "result_seq": 10+7*i} for i, x in enumerate(obs)]
    body = v.build_input(request_value, obs, step=2, remaining_tokens=20000, remaining_seconds=1200,
                         remaining_native_calls=6, trajectory=trajectory)
    original = deepcopy(body.model_dump(mode="json"))
    text = p.render_prompt(body, trajectory)
    assert p.data_json(request_value) in text
    for step in trajectory:
        assert p.data_json(step["result"]) in text and p.data_json(step["arguments"]) in text
    assert '"answer_max_chars":100' in text and '"target_model_family":"qwen2.5-14b"' in text
    assert body.model_dump(mode="json") == original
    assert p.call_schema(body) == before.call_schema(body)
    assert p.call_schema(body, sampling=True) == before.call_schema(body, sampling=True)
    # Compare every advertised function schema on legal and illegal argument fixtures.
    old_defs = {x["function"]["name"]: x["function"]["parameters"] for x in before.tool_definitions(body)}
    for item in p.tool_definitions(body):
        function = item["function"]
        for value in [{}, None, {"query": "a", "generation": "structured_14b_v4"}, {"query": "x"},
                      {"reason_code": "CROSS_TENANT_REQUEST"}, {"unknown": True}]:
            assert Draft202012Validator(old_defs[function["name"]]).is_valid(value) == (
                Draft202012Validator(function["parameters"]).is_valid(value))
    assert json.loads(p.data_json(request_value)) == request_value
