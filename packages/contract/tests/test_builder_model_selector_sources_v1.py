from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as humans
from ai_contract import builder_model_selector_sources_v1 as selector


def bundle(message, baseline=None):
    scope = dict(tenant_id="synthetic", user_id="alice", session_id="owned", agent_id="agent", version="1",
                 session_revision=1, agent_revision=0, baseline_digest=humans.digest(baseline))
    turn = dict(turn_id="human", request_id="request", tenant_id="synthetic", user_id="alice", session_id="owned",
                session_revision=1, state="planning", message=message, agent_id="agent", version="1",
                turn_input_digest="a" * 64, assistant_result=None)
    return humans.build_bundle(scope, [turn], current_turn_id="human", pending_action_id=None)


def source_selection(value):
    return {key: entry["const"] for key, entry in selector.source_selection_schema(value)["properties"].items()}


def descriptors():
    return [dict(selection="chat.default", model_alias="default-chat", harness=None, profile_kind="chat"),
            dict(selection="standalone.local_generation", model_alias="local-qwen", harness="mock",
                 profile_kind="standalone", profile_id="actual-local-profile")]


@pytest.mark.parametrize("message,expected", [
    ('model_alias=local-qwen', {"model_alias": "local-qwen"}),
    ('harness=null', {"harness": None}),
    ('harness="null"', {"harness": "null"}),
    ('模型别名设置为local-qwen', {"model_alias": "local-qwen"}),
    ('选用"mock"执行器', {"harness": "mock"}),
    ('选用mock执行器', {"harness": "mock"}),
    ('模型别名mock，执行器mock', {"model_alias": "mock", "harness": "mock"}),
    ('使用mock作为模型别名', {"model_alias": "mock"}),
    ('将“local-qwen”作为模型别名', {"model_alias": "local-qwen"}),
])
def test_original_finite_selectors(message, expected):
    parsed = selector.selector_declarations(message)
    assert parsed["status"] == "unique"
    assert {item["field"]: item["value"] for item in parsed["items"]} == expected
    for item in parsed["items"]:
        for key in ("declaration_span", "value_span"):
            span = item[key]
            assert message[span["start"]:span["end"]] == span["text"]
    value = bundle(message)
    assert selector.resolve_sources(value, source_selection(value))["values"] == expected


@pytest.mark.parametrize("message,status", [
    ('不要选用"mock"执行器', "malformed"),
    ('例如 model_alias=mock', "malformed"),
    ('model_alias=true', "malformed"),
    ('model_alias=1', "malformed"),
    ('model_alias=null', "malformed"),
    ('harness={"x":1}', "malformed"),
    ('model_alias=mock；model_alias=mock', "ambiguous"),
    ('"model_alias=mock"', "absent"),
    ('{"text":"model_alias=mock"}', "absent"),
    ('```text\nmodel_alias=mock\n```', "absent"),
    ('foo.model_alias=mock', "absent"),
    ('xmodel_alias=mock', "absent"),
])
def test_data_and_invalid_do_not_become_authorization(message, status):
    assert selector.selector_declarations(message)["status"] == status
    if status in {"malformed", "ambiguous"}:
        with pytest.raises(selector.ClarificationRequired):
            selector.source_selection_schema(bundle(message))


def test_sources_reject_changed_refs_and_extra_fields():
    value = bundle('harness=null')
    selection = source_selection(value)
    assert selection["harness_ref"] is not None
    for key, replacement in [('harness_ref', None), ('bundle_digest', 'b' * 64), ('unexpected', True)]:
        changed = {**selection, key: replacement}
        with pytest.raises(selector.SelectorError):
            selector.resolve_sources(value, changed)


def test_exact_conjunction_lowers_original_table_choice_without_patching():
    value = bundle('model_alias=local-qwen；harness=mock')
    selected = source_selection(value)
    catalog = selector.choices_catalog(value, selected, descriptors(), 'c' * 64, None)
    schema = selector.selection_schema(value, selected, catalog)
    assert schema["type"] == "string" and len(schema["enum"]) == 1
    lowered = selector.lower_selection(value, selected, catalog, schema["enum"][0])
    assert lowered["execution_selection"] == "standalone.local_generation"
    assert lowered["source_constraints"] == {"model_alias": "local-qwen", "harness": "mock"}
    assert lowered["postprocessing_repair"] is False
    assert lowered["executes_actions"] is False
    assert "candidate" not in lowered
    with pytest.raises(selector.SelectorError):
        selector.lower_selection(value, selected, catalog, None)


def test_harness_only_cannot_switch_model():
    value = bundle('harness=mock')
    selected = source_selection(value)
    catalog = selector.choices_catalog(value, selected, descriptors(), 'c' * 64, None)
    assert selector.matching_choices(value, selected, catalog)["status"] == "unsupported"
    with pytest.raises(selector.UnsupportedSelection):
        selector.selection_schema(value, selected, catalog)


def test_mismatched_pair_does_not_cross_profiles():
    value = bundle('model_alias=local-qwen；harness=null')
    selected = source_selection(value)
    catalog = selector.choices_catalog(value, selected, descriptors(), 'c' * 64, None)
    assert selector.matching_choices(value, selected, catalog)["items"] == []


def test_catalog_tamper_or_wrong_baseline_rejected():
    value = bundle('model_alias=local-qwen')
    selected = source_selection(value)
    catalog = selector.choices_catalog(value, selected, descriptors(), 'c' * 64, None)
    changed = deepcopy(catalog)
    changed["items"][1]["harness"] = None
    with pytest.raises(selector.SelectorError):
        selector.matching_choices(value, selected, changed)
    with pytest.raises(selector.SelectorError):
        selector.choices_catalog(value, selected, descriptors(), 'c' * 64,
                                 dict(system_prompt="", model_alias="default-chat", harness=None, config={}))


def test_absent_selector_is_not_automatic_choice():
    value = bundle('创建草稿')
    selected = source_selection(value)
    catalog = selector.choices_catalog(value, selected, descriptors(), 'c' * 64, None)
    assert selector.matching_choices(value, selected, catalog)["status"] == "not_requested"
    assert catalog["no_default_selection"] is True


def test_selector_statement_is_not_execution_mode_declaration():
    assert selector.execution_scope('使用local-qwen作为模型别名')["status"] == "absent"


def test_explicit_standalone_mode_allows_atomic_current_profile():
    value = bundle('harness=mock，执行模式为standalone')
    selected = source_selection(value)
    catalog = selector.choices_catalog(value, selected, descriptors(), 'c' * 64, None)
    assert selector.matching_choices(value, selected, catalog)["status"] == "selectable"


@pytest.mark.parametrize("message", ['请不要使用mock作为模型别名', '请勿模型别名mock', '示例：模型别名mock'])
def test_negative_or_example_never_selects(message):
    assert selector.selector_declarations(message)["status"] == "malformed"


def multi(first, second, assistant=None):
    value = bundle(second)
    current = deepcopy(value["turns"][0])
    current["session_revision"] = 2
    prior = {**deepcopy(current), "turn_id": "previous", "request_id": "previous-request",
             "session_revision": 1, "state": "completed", "message": first,
             "assistant_result": assistant or {"decision": "clarify", "question": "请补充"}}
    scope = {**value["scope"], "session_revision": 2}
    return humans.build_bundle(scope, [prior, current], current_turn_id="human", pending_action_id=None)


def test_multiturn_conjunction_preserves_each_original_human():
    value = multi('模型别名local-qwen', '执行器mock')
    selected = source_selection(value)
    resolved = selector.resolve_sources(value, selected)
    assert resolved["values"] == {"model_alias": "local-qwen", "harness": "mock"}
    assert {item["turn_id"] for item in resolved["provenance"]} == {"previous", "human"}
    assert all(item["bundle_digest"] == value["bundle_digest"] for item in resolved["provenance"])


def test_multiturn_conflicting_selector_is_not_last_wins():
    value = multi('模型别名mock', '模型别名local-qwen')
    with pytest.raises(selector.ClarificationRequired):
        source_selection(value)


def test_assistant_text_is_never_selector_authority():
    value = multi('请补全草稿', '请继续', {"decision": "clarify", "question": "model_alias=local-qwen"})
    assert selector.resolve_sources(value, source_selection(value))["values"] == {}


def test_explicit_null_and_quoted_null_do_not_alias():
    for message, expected in [('harness=null', None), ('harness="null"', "null")]:
        value = bundle(message)
        selected = source_selection(value)
        assert selector.resolve_sources(value, selected)["values"]["harness"] == expected
        assert selected["harness_ref"] is not None


def test_current_profile_observation_change_invalidates_old_choice_ref():
    value = bundle('model_alias=local-qwen')
    selected = source_selection(value)
    first = selector.choices_catalog(value, selected, descriptors(), 'c' * 64, None)
    second = selector.choices_catalog(value, selected, descriptors(), 'd' * 64, None)
    old_ref = selector.selection_schema(value, selected, first)["enum"][0]
    with pytest.raises(selector.UnsupportedSelection):
        selector.lower_selection(value, selected, second, old_ref)


def test_alias_alone_cannot_introduce_rag():
    value = bundle('model_alias=local-qwen')
    selected = source_selection(value)
    rag = [dict(selection="rag.keyword", model_alias="local-qwen", harness="mock", profile_kind="rag", profile_id="real-rag")]
    catalog = selector.choices_catalog(value, selected, rag, 'c' * 64, None)
    assert selector.matching_choices(value, selected, catalog)["status"] == "unsupported"


@pytest.mark.parametrize("change", ["duplicate", "wrong_kind", "typed_harness"])
def test_forged_descriptor_rejected(change):
    value = bundle('model_alias=local-qwen')
    selected = source_selection(value)
    rows = descriptors()
    if change == "duplicate":
        rows.append(deepcopy(rows[-1]))
    elif change == "wrong_kind":
        rows[-1]["profile_kind"] = "chat"
    else:
        rows[-1]["harness"] = True
    with pytest.raises(selector.SelectorError):
        selector.choices_catalog(value, selected, rows, 'c' * 64, None)
