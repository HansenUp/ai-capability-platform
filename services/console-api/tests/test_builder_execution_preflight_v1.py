from copy import deepcopy

import pytest

from console_api.builder_execution_preflight_v1 import preflight


def draft(config):
    return {"system_prompt": "exact", "model_alias": "local-qwen", "harness": "mock", "config": config}


@pytest.mark.parametrize("config,baseline,mode,reason", [
    ({"tools": []}, None, "none", None),
    ({}, None, "inherit", "BUILDER_NEW_TARGET_INHERIT_UNAVAILABLE"),
    ({}, {**draft({}), "status": "draft", "revision": 1}, "inherit", "BUILDER_TEXT_TOOLS_INHERITED_UNSUPPORTED"),
    ({"tools": ["echo"]}, None, "selected", "BUILDER_TEXT_SELECTED_TOOLS_UNSUPPORTED"),
    ({"tools": ["denied"]}, None, "selected", "BUILDER_TOOL_NOT_CURRENTLY_AUTHORIZED"),
    ({"tools": None}, None, "invalid", "BUILDER_TOOLS_INVALID"),
    ({"tools": ["echo", "echo"]}, None, "invalid", "BUILDER_TOOLS_INVALID"),
    ({"tools": [], "rag": {}}, None, "none", "BUILDER_LOCAL_TEXT_PROFILE_INCOMPATIBLE"),
])
def test_preflight_support_is_not_authorization_and_never_changes_values(config, baseline, mode, reason):
    candidate = draft({**config, "extension": {"null": None, "array": [False, 0]}})
    original = deepcopy((candidate, baseline))
    result = preflight(candidate, baseline=baseline, authorized_tools=["echo"])
    assert result["tool_mode"] == mode and result["reason_code"] == reason
    assert result["quality_eligible"] is False and result["authorizes_actions"] is False
    assert (candidate, baseline) == original


@pytest.mark.parametrize("catalog", [None, ["echo", "echo"], [True], [""]])
def test_catalog_must_be_explicit_well_formed(catalog):
    with pytest.raises(ValueError):
        preflight(draft({"tools": []}), baseline=None, authorized_tools=catalog)
