"""New source roles have a real guarded compiler consumer; no model calls."""

from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as sources
from runtime.execution import builder_multiturn_sources_v2 as human
from runtime.execution import builder_multiturn_tool_sources_v2 as tool_sources
from runtime.execution import builder_staged_intent_tools_v2 as composer


def fixture(message):
    scope = {
        "tenant_id": "default",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": sources.digest(None),
    }
    turn = {
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "current",
        "request_id": "request",
        "state": "planning",
        "message": message,
        "turn_input_digest": "b" * 64,
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [turn], current_turn_id="current", pending_action_id=None)
    hschema = human.selection_schema(bundle)
    h = {key: (value["const"] if "const" in value else value["enum"][0]) for key, value in hschema["properties"].items()}
    tschema = tool_sources.selection_schema(bundle)
    t = {key: (value["const"] if "const" in value else value["enum"][0]) for key, value in tschema["properties"].items()}
    plan = {"message": message, "history": [], "baseline": None, "capabilities": None}
    current = {
        "tenant_id": "default",
        "subject": "human:alice",
        "session_id": scope["session_id"],
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "baseline_digest": sources.digest(None),
    }
    return bundle, h, t, plan, current


@pytest.mark.parametrize(
    "persona", ["请把系统提示词设置为“公开合成助手”", "系统提示词必须逐字保存为“公开合成助手”", "人设请完整保留为“公开合成助手”"]
)
def test_public_role_refs_compile_exact_typed_originals(persona):
    message = persona + '；采用chat执行方式。保留config.x_alpha={"enabled":false,"count":1,"ratio":1.0,"empty":null}；业务工具设置为none'
    bundle, h, t, plan, current = fixture(message)
    before = deepcopy(bundle)
    record = composer.record_requirements(bundle, h, t, plan)
    candidate, proof = composer.compile_proposal(
        bundle,
        h,
        t,
        execution_selection="chat.default",
        tool_selection={"mode": "none"},
        plan_input=plan,
        current_scope=current,
        observations=[
            {"tool_name": "read_current_draft", "result": {"baseline": None}},
            {"tool_name": "record_requirements", "result": record},
        ],
    )
    assert candidate.draft.system_prompt == "公开合成助手"
    assert candidate.draft.config["tools"] == []
    assert candidate.draft.config["x_alpha"] == {"enabled": False, "count": 1, "ratio": 1.0, "empty": None}
    assert type(candidate.draft.config["x_alpha"]["ratio"]) is float
    assert before == bundle
    assert proof["postprocessing_repair"] is False


def test_wrong_ref_and_multiple_roles_do_not_compile():
    bundle, h, t, plan, current = fixture("请把系统提示词设置为“公开助手”；执行模式为chat；工具模式为none")
    h["persona_ref"] = "f" * 16
    with pytest.raises(ValueError):
        composer.record_requirements(bundle, h, t, plan)
    with pytest.raises(human.ClarificationRequired):
        fixture("人设为“甲”；系统提示词为“乙”；工具模式为none")
