"""Replay persisted two-tool events without re-normalizing callback output.

Actual version validators/record producers and RunEventRow shapes; engineering
test only, no Runner, authenticated callback, live model or database writes.
"""

import hashlib
from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as human
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_tools_v22 as adapter
from runtime.execution import builder_multiturn_sources_v1 as fields
from runtime.execution import builder_multiturn_tool_sources_v1 as tool_fields
from runtime.execution import builder_staged_tool_policy_v5 as old
from runtime.execution import builder_staged_tool_policy_v6 as new
from runtime.state import db


def source():
    message = '系统提示词逐字为“公开工程助手。”；执行模式为chat；保留config.x={"enabled":false,"n":0,"ratio":0.5,"nil":null}'
    scope = {
        "tenant_id": "synthetic",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "business-target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": human.digest(None),
    }
    row = {
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "b" * 32,
        "request_id": "c" * 32,
        "state": "planning",
        "message": message,
        "turn_input_digest": "d" * 64,
        "assistant_result": None,
    }
    bundle = human.build_bundle(scope, [row], current_turn_id=row["turn_id"], pending_action_id=None)
    return bundle, {"message": message, "history": [], "baseline": None, "capabilities": None}


def envelope(binding, name, result):
    return {
        "protocol": "managed-builder-tool-observation-v1",
        **{key: binding[key] for key in ("run_id", "session_id", "turn_id", "tenant_id", "subject", "definition_digest")},
        "tool_name": name,
        "result": deepcopy(result),
        "result_digest": hashlib.sha256(bridge.definition.canonical(result)).hexdigest(),
    }


def record_call(bundle, plan, version):
    if version == 21:
        schema = old.staged.requirements_schema(plan)
        requirements = {
            "protocol": "builder-staged-native-requirements-v4",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": schema["$defs"]["staged_persona_ref"]["enum"][0],
            "config_merge_ref": schema["$defs"]["staged_config_merge_ref"]["enum"][0],
        }
        return {"name": "record_requirements", "arguments": {"requirements": requirements}}, old.staged.record_requirements(
            requirements, plan
        )
    catalog = fields.field_catalog(bundle)
    selection = {
        "protocol": fields.PROTOCOL,
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        **{key + "_ref": value["items"][0]["field_ref"] for key, value in catalog["fields"].items()},
    }
    tool_catalog = tool_fields.tool_field_catalog(bundle)
    arguments = {
        "human_selection": selection,
        "tools_source_selection": {
            "protocol": tool_fields.PROTOCOL,
            "bundle_digest": tool_catalog["bundle_digest"],
            "catalog_digest": tool_catalog["catalog_digest"],
            "tools_ref": None,
        },
        "execution": "chat",
        "rag_generation": None,
    }
    return {"name": "record_requirements", "arguments": arguments}, new.record_requirements(arguments, plan, source_bundle=bundle)


@pytest.mark.parametrize("version", [21, 22])
def test_two_persisted_tool_steps_can_be_reread_without_second_normalization(version, monkeypatch):
    bundle, plan = source()
    binding = {
        "run_id": "run_" + "e" * 32,
        "session_id": "a" * 64,
        "turn_id": "b" * 32,
        "tenant_id": "synthetic",
        "subject": "human:alice",
        "definition_digest": "f" * 64,
        "agent_version": "managed-builder-v" + str(version),
        "plan_input": plan,
    }
    if version == 22:
        binding["source_bundle"] = bundle
    policy = old if version == 21 else new
    read = {"name": "read_current_draft", "arguments": {}}
    call, result = record_call(bundle, plan, version)
    steps = [(read, {"baseline": None}), (call, result)]
    previous, rows = [], [db.RunEventRow(run_id=binding["run_id"], seq=1, type="run.created", payload={})]
    for index, (current, value) in enumerate(steps):
        output = envelope(binding, current["name"], value)
        if version == 22:
            # This is the one callback-bound normalization before persistence.
            output = adapter.normalize_tool_result(binding, current, previous, None, output)
        call_id = str(index + 1) * 32
        rows.extend(
            [
                db.RunEventRow(
                    run_id=binding["run_id"],
                    seq=3 + index * 7,
                    type="tool.requested",
                    payload={"call_id": call_id, "tool": current["name"], "input": deepcopy(current["arguments"])},
                ),
                db.RunEventRow(
                    run_id=binding["run_id"],
                    seq=7 + index * 7,
                    type="tool.result",
                    payload={"call_id": call_id, "status": "ok", "output": deepcopy(output)},
                ),
            ]
        )
        previous.append({"tool_name": current["name"], "result": deepcopy(output["result"])})

    def forbidden(*args, **kwargs):
        raise AssertionError("Persisted callback result must never be normalized again while reading")

    monkeypatch.setattr(adapter, "normalize_tool_result", forbidden)
    snapshot = human.canonical([{"seq": row.seq, "type": row.type, "payload": row.payload} for row in rows])
    first = bridge.paired_context(rows, binding, policy.check_call)
    second = bridge.paired_context(rows, binding, policy.check_call)
    assert human.canonical(first) == human.canonical(second)
    assert first["observations"] == previous
    assert [(v["request_seq"], v["result_seq"]) for v in first["trajectory"]] == [(3, 7), (10, 14)]
    assert first["trajectory"][1]["arguments"] == call["arguments"]
    assert snapshot == human.canonical([{"seq": row.seq, "type": row.type, "payload": row.payload} for row in rows])
