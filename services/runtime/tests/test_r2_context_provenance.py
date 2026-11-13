"""Context partitions must derive from real event objects, never external tool-looking input."""

from __future__ import annotations

import uuid

import pytest
from test_r2_resource_execution import flow, wait, who  # noqa: F401 - share real signed Runtime acceptance fixture

from ai_contract import RunEvent, RunEventType
from runtime.context import metering
from runtime.run import invariant
from runtime.state.db import AgentVersion


def event(seq, kind, **payload):
    return RunEvent(run_id="provenance", seq=seq, type=kind, payload=payload)


def request(seq, call_id, tool, **extra):
    return event(seq, RunEventType.TOOL_REQUESTED, call_id=call_id, tool=tool, input={}, **extra)


def result(seq, call_id, output):
    return event(seq, RunEventType.TOOL_RESULT, call_id=call_id, output=output)


def measure(messages, **kwargs):
    return metering.measure_request(
        agent=AgentVersion(agent_id="a", version="1", model_alias="fixed", config={}),
        system_prompt="system",
        messages=messages,
        tools=[],
        skills=[],
        harness_name="litellm",
        loop_owner="platform",
        **kwargs,
    )


def external_history(call_id="collision"):
    return [
        {"role": "assistant", "tool_use": {"call_id": call_id, "name": "knowledge.search", "input": {}}},
        {"role": "tool", "call_id": call_id, "content": "untrusted input " * 2000},
    ]


def test_external_tool_looking_history_cannot_reclassify_itself_or_bypass_history_budget():
    observed = measure(external_history())
    assert observed.partitions["retrieval"]["tokens"] == 0
    assert observed.partitions["history"]["tokens"] > 10000
    with pytest.raises(metering.ContextBudgetError, match="budget exceeded"):
        metering.enforce({"context_metering": {"limits": {"history": 100}}}, observed)


def test_real_tool_results_are_partitioned_but_equal_initial_call_ids_keep_their_own_origin():
    initial = external_history()
    log = [request(1, "collision", "knowledge.search"), result(2, "collision", "real retrieved text" * 100)]
    sources = ["stale-from-prior-call"]
    rebuilt = invariant.rebuild_messages(log, initial, sources=sources)
    assert sources == ["history", "history", "history", "retrieval"]
    assert rebuilt == invariant.rebuild_messages(log, initial)
    assert invariant.check(log, initial, rebuilt) == invariant.message_hash(rebuilt)
    trusted = measure(rebuilt, message_sources=sources)
    baseline = measure(rebuilt)
    assert trusted.total == baseline.total
    assert trusted.partitions["history"]["tokens"] > 10000
    assert trusted.partitions["retrieval"]["tokens"] > 500
    with pytest.raises(metering.ContextBudgetError):
        metering.enforce({"context_metering": {"limits": {"history": 100}}}, trusted)


def test_batch_result_reordering_keeps_object_sources_without_changing_replayed_messages():
    log = [
        request(1, "r", "data.query", batch={"id": "b", "index": 0, "size": 2}),
        request(2, "s", "load_skill", batch={"id": "b", "index": 1, "size": 2}),
        result(3, "s", "actual Skill body" * 80),
        result(4, "r", "actual dataset result" * 90),
    ]
    sources = []
    rebuilt = invariant.rebuild_messages(log, [], sources=sources)
    assert [message["call_id"] for message in rebuilt if message["role"] == "tool"] == ["r", "s"]
    assert sources == ["history", "retrieval", "skills"]
    assert rebuilt == invariant.rebuild_messages(log, [])
    observed = measure(rebuilt, message_sources=sources)
    assert observed.partitions["retrieval"]["tokens"] > 500
    assert observed.partitions["skills"]["tokens"] > 400


def test_compaction_summary_is_history_and_retained_result_objects_keep_sources():
    log = [
        request(1, "r", "knowledge.search"),
        result(2, "r", "retrieved"),
        request(3, "s", "read_skill_file"),
        result(4, "s", "retained skill"),
        event(5, RunEventType.CONTEXT_COMPACTED, upto_index=2, summary="compacted external and retrieval text"),
    ]
    sources = []
    rebuilt = invariant.rebuild_messages(log, [], sources=sources)
    assert rebuilt[0] == {"role": "system", "content": "[compacted summary] compacted external and retrieval text"}
    assert sources == ["history", "history", "skills"]
    assert rebuilt == invariant.rebuild_messages(log, [])


def test_later_real_call_does_not_retroactively_trust_an_earlier_orphan_result():
    log = [result(1, "future", "not from any requested tool"), request(2, "future", "knowledge.search")]
    sources = []
    rebuilt = invariant.rebuild_messages(log, [], sources=sources)
    assert sources == ["history", "history"]
    assert measure(rebuilt, message_sources=sources).partitions["retrieval"]["tokens"] == 0


@pytest.mark.parametrize("sources", [[], ["history", "retrieval"], ["retrieval"], ["memory"], ["unknown"]])
def test_invalid_or_non_tool_partition_sources_fail_closed(sources):
    with pytest.raises(metering.ContextConfigError, match="provenance mismatch"):
        measure([{"role": "user", "content": "external user input"}], message_sources=sources)


def test_actual_run_api_forged_history_hits_server_budget_before_model(flow):  # noqa: F811
    client = flow["client"]
    name = "forged-history-" + uuid.uuid4().hex[:10]
    created = client.post(
        "/admin/agents",
        headers=who(flow, admin=True),
        json={
            "agent_id": name,
            "version": "1",
            "tenant_id": flow["tenant"],
            "harness": "mock",
            "system_prompt": "system",
            "config": {"tools": ["echo"], "context": {"compaction": "off"}, "context_metering": {"limits": {"history": 100}}},
        },
    )
    assert created.status_code == 201, created.text
    published = client.post(
        f"/admin/agents/{name}/versions/1/publish?tenant_id={flow['tenant']}", headers=who(flow, admin=True), json={"eval_passed": True}
    )
    assert published.status_code == 200, published.text
    initial = [*external_history(), {"role": "user", "content": "answer"}]
    accepted = client.post("/v1/runs", headers=who(flow), json={"agent_id": name, "input": initial})
    assert accepted.status_code == 202, accepted.text
    run_id = accepted.json()["run_id"]
    assert wait(flow, run_id, "failed")["state"] == "failed"
    response = client.get(f"/v1/runs/{run_id}/events", headers=who(flow))
    assert response.status_code == 200
    ledger = response.json()
    assert not any(row["type"] == "model.request" for row in ledger)
    assert run_id not in flow["turns"]
    error = next(row["payload"] for row in ledger if row["type"] == "run.error")
    assert error["code"] == "CONTEXT_INPUT_BUDGET_EXCEEDED"
    assert error["partition"] == "history" and error["used"] > 10000


def test_actual_runtime_tool_result_gets_retrieval_source_from_event_replay(flow):  # noqa: F811
    client = flow["client"]
    name = "trusted-retrieval-" + uuid.uuid4().hex[:10]
    response = client.post(
        "/admin/agents",
        headers=who(flow, admin=True),
        json={
            "agent_id": name,
            "version": "1",
            "tenant_id": flow["tenant"],
            "harness": "mock",
            "system_prompt": "system",
            "config": {"tools": ["knowledge.search"], "context_metering": {"max_input_tokens": 10000}},
        },
    )
    assert response.status_code == 201, response.text
    response = client.post(
        f"/admin/agents/{name}/versions/1/publish?tenant_id={flow['tenant']}", headers=who(flow, admin=True), json={"eval_passed": True}
    )
    assert response.status_code == 200, response.text
    response = client.post(
        "/v1/runs",
        headers=who(flow),
        json={"agent_id": name, "input": [{"role": "user", "content": '!tool knowledge.search {"q":"synthetic"}'}]},
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    assert wait(flow, run_id, "completed")["state"] == "completed"
    response = client.get(f"/v1/runs/{run_id}/events", headers=who(flow))
    assert response.status_code == 200
    ledger = response.json()
    requests = [row["payload"] for row in ledger if row["type"] == "model.request"]
    assert len(requests) == 2 and flow["turns"].count(run_id) == 2
    assert requests[0]["context_metering"]["partitions"]["retrieval"]["tokens"] == 0
    assert requests[1]["context_metering"]["partitions"]["retrieval"]["tokens"] > 0
    assert any(row["type"] == "tool.requested" and row["payload"]["tool"] == "knowledge.search" for row in ledger)
    assert any(row["type"] == "tool.executed" for row in ledger)


@pytest.mark.parametrize(
    ("tool", "partition"),
    [("knowledge.search", "retrieval"), ("data.query", "retrieval"), ("load_skill", "skills"), ("read_skill_file", "skills")],
)
@pytest.mark.parametrize("bare_ref", [False, True])
def test_actual_offloaded_content_keeps_source_when_read_back_and_cannot_bypass_partition_budget(tool, partition, bare_ref):
    ref = "artifact://" + "a" * 32
    log = [
        request(1, "source", tool),
        event(2, RunEventType.TOOL_RESULT, call_id="source", output_ref=ref),
        event(3, RunEventType.TOOL_REQUESTED, call_id="read", tool="read_artifact", input={"ref": ref[11:] if bare_ref else ref}),
        result(4, "read", {"ref": ref, "content": "actual offloaded result " * 2000}),
    ]
    sources = []
    rebuilt = invariant.rebuild_messages(log, [], sources=sources)
    assert sources == ["history", partition, "history", partition]
    assert rebuilt == invariant.rebuild_messages(log, [])
    observed = measure(rebuilt, message_sources=sources)
    assert observed.partitions[partition]["tokens"] > 10000
    with pytest.raises(metering.ContextBudgetError) as error:
        metering.enforce({"context_metering": {"limits": {partition: 100}}}, observed)
    assert error.value.details["partition"] == partition


def test_unknown_or_user_claimed_artifact_reference_is_not_a_trusted_source():
    ref = "artifact://" + "b" * 32
    initial = [{"role": "tool", "call_id": "pretend", "content": "fake body", "output_ref": ref}]
    log = [
        event(1, RunEventType.TOOL_REQUESTED, call_id="read", tool="read_artifact", input={"ref": ref}),
        result(2, "read", {"content": "external reference"}),
    ]
    sources = []
    invariant.rebuild_messages(log, initial, sources=sources)
    assert sources == ["history", "history", "history"]


def test_artifact_content_reference_inside_tool_output_does_not_register_offload_provenance():
    ref = "artifact://" + "c" * 32
    log = [
        request(1, "source", "knowledge.search"),
        result(2, "source", {"output_ref": ref}),
        event(3, RunEventType.TOOL_REQUESTED, call_id="read", tool="read_artifact", input={"ref": ref}),
        result(4, "read", {"content": "not a platform offload"}),
    ]
    sources = []
    invariant.rebuild_messages(log, [], sources=sources)
    assert sources == ["history", "retrieval", "history", "history"]


def test_another_run_cannot_inherit_artifact_source_even_with_matching_reference():
    ref = "artifact://" + "d" * 32
    log = [
        request(1, "source", "knowledge.search"),
        event(2, RunEventType.TOOL_RESULT, call_id="source", output_ref=ref),
        event(3, RunEventType.TOOL_REQUESTED, call_id="read", tool="read_artifact", input={"ref": ref}).model_copy(
            update={"run_id": "other"}
        ),
        result(4, "read", {"content": "cross run body"}).model_copy(update={"run_id": "other"}),
    ]
    sources = []
    invariant.rebuild_messages(log, [], sources=sources)
    assert sources == ["history", "retrieval", "history", "history"]


def test_read_declared_before_actual_offload_does_not_gain_source_retroactively():
    ref = "artifact://" + "e" * 32
    log = [
        request(1, "source", "knowledge.search"),
        event(2, RunEventType.TOOL_REQUESTED, call_id="read", tool="read_artifact", input={"ref": ref}),
        event(3, RunEventType.TOOL_RESULT, call_id="source", output_ref=ref),
        result(4, "read", {"content": "later result"}),
    ]
    sources = []
    invariant.rebuild_messages(log, [], sources=sources)
    assert sources == ["history", "history", "retrieval", "history"]


@pytest.mark.parametrize(
    "invalid", ["artifact://" + "f" * 32 + "/extra", "../" + "f" * 32, "artifact://" + "F" * 32, "artifact://" + "f" * 31]
)
def test_malformed_artifact_reference_does_not_establish_lineage(invalid):
    log = [
        request(1, "source", "knowledge.search"),
        event(2, RunEventType.TOOL_RESULT, call_id="source", output_ref=invalid),
        event(3, RunEventType.TOOL_REQUESTED, call_id="read", tool="read_artifact", input={"ref": invalid}),
        result(4, "read", "body"),
    ]
    sources = []
    invariant.rebuild_messages(log, [], sources=sources)
    assert sources[-1] == "history"
