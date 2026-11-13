"""Cross-field sampling and lossless literal-source projection; no model."""

from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from test_builder_staged_intent import case
from test_builder_staged_tool_policy_v1 import pair

from runtime.execution import builder_staged_intent as legacy
from runtime.execution import builder_staged_intent_v2 as stage
from runtime.execution import builder_staged_tool_policy_v2 as policy
from runtime.execution import builder_staged_tool_protocol_v2 as protocol


def native_requirements(req, original):
    catalog = stage.literal_catalog(original)

    def ref(span):
        if span is None:
            return None
        return next(v["literal_ref"] for v in catalog if all(v[k] == span[k] for k in ("start", "end", "sha256")))

    return {
        "protocol": "builder-staged-native-requirements-v2",
        "execution": req["execution"],
        "rag_generation": req["rag_generation"],
        "persona_ref": ref(req["persona_span"]),
        "config_merge_ref": ref(req["config_merge_span"]),
    }


def body(original, observations, trajectory):
    return policy.build_input(
        original,
        observations,
        step=len(observations),
        remaining_tokens=24000,
        remaining_seconds=900,
        remaining_native_calls=8 - len(observations),
        trajectory=trajectory,
    )


@pytest.mark.parametrize(
    "execution,generation,valid",
    [
        ("chat", None, True),
        ("standalone", None, True),
        ("rag", "keyword", True),
        ("rag", "structured_14b_v4", True),
        ("standalone", "structured_v2", False),
        ("chat", "legacy", False),
        ("rag", None, False),
        ("keep", None, False),
    ],
)
def test_full_record_sampling_contract(execution, generation, valid):
    original, req, read, *_ = case()
    native = native_requirements(req, original)
    native.update(execution=execution, rag_generation=generation)
    b = body(original, read, [pair("read_current_draft", {}, read[0]["result"], 1)])
    call = {"name": "record_requirements", "arguments": {"requirements": native}}
    assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call) == valid
    assert Draft202012Validator(policy.validation_schema(b)).is_valid(call) == valid
    if not valid:
        with pytest.raises(ValueError):
            protocol.parse_native("<tool_call>" + stage.canonical(call) + "</tool_call>", b)


def test_keep_baseline_and_runtime_pair_guard():
    original, req, read, *_ = case(baseline={"system_prompt": "x", "model_alias": "default-chat", "harness": None, "config": {"x": False}})
    native = native_requirements(req, original)
    native.update(execution="keep", rag_generation=None)
    assert Draft202012Validator(stage.requirements_schema(original)).is_valid(native)
    native.update(execution="standalone", rag_generation="structured_v2")
    with pytest.raises(ValueError):
        stage.record_requirements(native, original)
    with pytest.raises(ValueError):
        policy.check_call({"name": "record_requirements", "arguments": {"requirements": native}})


def test_projection_is_original_coordinates_and_reconstructible():
    original, req, read, *_ = case()
    original["message"] += ' 保留config.x_flags={"title":"原文","default":false,"n":1.0}'
    frozen = deepcopy(original)
    full = legacy.literal_catalog(original)
    compact = stage.prompt_literal_catalog(original)
    assert [{**v, "literal_ref": v["literal_ref"][:16]} for v in full] == stage.literal_catalog(original)
    assert compact == [
        {"literal_ref": v["literal_ref"][:16], "kind": v["kind"], "text": v["text"], **({"path": v["path"]} if "path" in v else {})}
        for v in full
    ]
    for item in compact:
        match = next(v for v in full if v["literal_ref"][:16] == item["literal_ref"])
        assert item["text"] == match["text"]
        assert item.get("path") == match.get("path")
    b = body(original, read, [pair("read_current_draft", {}, read[0]["result"], 1)])
    rendered = policy.prompt(b)
    assert "literal_source_binding" in rendered
    assert b.plan_input.model_dump(mode="json") == original and original == frozen
    assert b.trajectory[0]["arguments"] == {} and b.trajectory[0]["result"] == read[0]["result"]
    assert stage.literal_projection_binding(original)["full_catalog_digest"] == stage.digest(full)


def test_new_versions_and_raw_contract_pair():
    assert policy.POLICY == "builder-managed-staged-decision-v2"
    assert protocol.PROTOCOL == "builder-staged-native-functions-v2"
    assert policy.MAX_NATIVE_CALLS == 8
    raw = next(v for v in policy.raw_tool_definitions() if v["name"] == "record_requirements")["input_schema"]
    original, req, *_ = case()
    n = native_requirements(req, original)
    n.update(execution="chat", rag_generation="legacy")
    assert not Draft202012Validator(raw).is_valid({"requirements": n})


def test_catalog_only_when_recording_full_source_always_retained():
    original, req, read, *_ = case()
    initial = body(original, [], [])
    assert protocol.literal_prompt_view(initial) == {}
    native = native_requirements(req, original)
    recorded = stage.record_requirements(native, original)
    obs = [*read, {"tool_name": "record_requirements", "result": recorded}]
    traj = [pair("read_current_draft", {}, read[0]["result"], 1), pair("record_requirements", {"requirements": native}, recorded, 2)]
    current = body(original, obs, traj)
    assert protocol.literal_prompt_view(current) == {}
    assert current.plan_input.model_dump(mode="json") == original
    assert current.trajectory == traj
    policy.prompt(current)  # also revalidates the complete real historical pairs


def test_shared_leaves_are_local_schema_refs_and_reject_extra_or_forged_ref():
    original, req, read, *_ = case()
    b = body(original, read, [pair("read_current_draft", {}, read[0]["result"], 1)])
    schema = policy.sampling_schema(b)
    assert set(schema["$defs"]) == {"staged_persona_ref", "staged_config_merge_ref"}
    requirements = schema["oneOf"][0]["properties"]["arguments"]["properties"]["requirements"]
    for branch in requirements["oneOf"]:
        assert branch["properties"]["persona_ref"] == {"$ref": "#/$defs/staged_persona_ref"}
    native = native_requirements(req, original)
    call = {"name": "record_requirements", "arguments": {"requirements": native}}
    for key, value in (("persona_ref", "0" * 64), ("config_merge_ref", "1" * 64), ("extra", True)):
        altered = deepcopy(call)
        altered["arguments"]["requirements"][key] = value
        assert not Draft202012Validator(schema).is_valid(altered)


def test_parameter_projection_uses_only_reachable_schema_definitions():
    original, req, read, *_ = case()
    b = body(original, read, [pair("read_current_draft", {}, read[0]["result"], 1)])
    schema = policy.validation_schema(b)
    unchanged = deepcopy(schema)
    for branch in schema["oneOf"]:
        name = branch["properties"]["name"]["const"]
        parameters = protocol.parameters_with_referenced_defs(branch["properties"]["arguments"], schema["$defs"])
        if name == "record_requirements":
            assert set(parameters["$defs"]) == {"staged_persona_ref", "staged_config_merge_ref"}
        else:
            assert "$defs" not in parameters
    assert schema == unchanged
    opaque = {"const": {"$ref": "#/$defs/not_a_schema", "title": "preserve"}}
    assert protocol.parameters_with_referenced_defs(opaque, {}) == opaque


def test_short_prefix_collisions_are_closed_and_full_digests_preserved():
    original, req, *_ = case()
    full = legacy.literal_catalog(original)
    short = stage.literal_catalog(original)
    assert stage.full_literal_catalog(original) == full
    for a, b in zip(full, short, strict=True):
        assert b == {**a, "literal_ref": a["literal_ref"][:16]}
        assert len(b["sha256"]) == 64
    collision = [{"literal_ref": "a" * 16 + "b" * 48}, {"literal_ref": "a" * 16 + "c" * 48}]
    with pytest.raises(stage.StageError, match="collision"):
        stage.shorten_literal_references(collision)
    assert collision[0]["literal_ref"] == "a" * 16 + "b" * 48
    native = native_requirements(req, original)
    native["persona_ref"] = full[0]["literal_ref"]
    with pytest.raises(ValueError):
        stage.record_requirements(native, original)
