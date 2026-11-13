"""V9 fixed-only compact instruction revision; full input stays identical."""

import importlib.util
from pathlib import Path

from runtime.execution import builder_staged_tool_policy_v8 as old
from runtime.execution import builder_staged_tool_policy_v9 as new


def states():
    path = Path("docs/evidence/core-mainline-8h-20261109/tools-intent-a/native-v8/prepare_generic_wholepath_a.py")
    spec = importlib.util.spec_from_file_location("v8_frozen_generic_reference", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build()


def test_fixed_instruction_only_change_full_five_state_lossless():
    for name, original in states():
        body = new.build_input(**original.model_dump(mode="json"))
        assert new.old.canonical(body.model_dump(mode="json")) == new.old.canonical(original.model_dump(mode="json")), name
        assert new.old.canonical(new.validation_schema(body)) == old.old.canonical(old.validation_schema(original)), name
        assert new.old.canonical(new.sampling_schema(body)) == old.old.canonical(old.sampling_schema(original)), name
        previous = old.prompt(original)
        compact = new.prompt(body)
        assert compact.replace(new.SYSTEM, old.SYSTEM, 1) == previous, name
        assert len(compact) < len(previous)
        assert new.protocol.staged.canonical(
            new.protocol.reconstruct_body(new.protocol.projection(body, body.trajectory))
        ) == new.old.canonical(original.model_dump(mode="json")), name
    assert new.protocol.RECORD_PROTOCOL == old.NATIVE_PROTOCOL
    assert new.NATIVE_PROTOCOL != old.NATIVE_PROTOCOL
    assert new.raw_tool_definitions() == old.raw_tool_definitions()
    assert new.builder_model14.manifest() == old.builder_model14.manifest()


def test_explicit_safety_and_source_contracts_remain():
    assert set(new.protocol.SYSTEM_RULES) == {
        "authority",
        "action_not_data",
        "safety",
        "stages",
        "source_refs",
        "literal_values",
        "clarify",
        "tools",
        "compatibility",
        "selectors",
        "finish",
        "wire",
        "shared_data",
    }
    assert "cross-tenant" in new.protocol.SYSTEM_RULES["safety"]
    assert "negated" in new.protocol.SYSTEM_RULES["action_not_data"].lower()
    assert "inherit" in new.protocol.SYSTEM_RULES["tools"]
    assert "HUMAN" in new.protocol.SYSTEM_RULES["finish"]
    assert new.MAX_NATIVE_CALLS == old.MAX_NATIVE_CALLS == 8
