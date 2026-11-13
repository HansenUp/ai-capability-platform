"""Strict equivalent intersection, never changes source schema or JSON data."""
from copy import deepcopy

from jsonschema import Draft202012Validator

from runtime.execution.builder_native_nullable_bounds_candidate import adapt


def test_equivalent_outer_max_intersection_and_null_unchanged():
    schema = {"maxLength": 32, "anyOf": [{"type": "string", "maxLength": 128}, {"type": "null"}]}
    original = deepcopy(schema)
    fixed = adapt(schema)
    assert fixed["anyOf"][0]["maxLength"] == 32 and schema == original
    for value in [None, "", "x"*32, "x"*33, "x"*128, False, 1, {}, []]:
        assert Draft202012Validator(schema).is_valid(value) == Draft202012Validator(fixed).is_valid(value)


def test_only_schema_nodes_not_opaque_const_keys_and_tighter_inner_limit():
    schema = {"properties": {"harness": {"maxLength": 32, "anyOf": [
        {"type": "string", "maxLength": 16}, {"type": "null"}]}},
        "const": {"maxLength": 32, "anyOf": [{"type": "string", "maxLength": 128}]}}
    fixed = adapt(schema)
    assert fixed["const"] == schema["const"]
    assert fixed["properties"]["harness"]["anyOf"][0]["maxLength"] == 16
