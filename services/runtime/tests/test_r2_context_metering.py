"""Actual request provenance, non-fabricated unknowns and pre-model context budgets."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from ai_contract import ErrorEvent, HookSet, RunEventType, SessionSpec, SkillDir, TextEvent, ToolSpec, TurnInput
from runtime.assemble import assembler
from runtime.context import metering
from runtime.harness import registry
from runtime.harness.litellm import LiteLLMHarness
from runtime.harness.mock import MockHarness
from runtime.llm.client import LLMClient
from runtime.loop import runner
from runtime.state import db
from runtime.state.db import AgentVersion
from runtime.state.eventlog import EventLog


def agent(config: dict[str, Any] | None = None) -> AgentVersion:
    return AgentVersion(
        agent_id="meter-test",
        version="v1",
        model_alias="synthetic-version-1",
        harness="litellm",
        system_prompt="private system",
        config=config or {},
    )


def measure(**overrides: Any) -> metering.RequestMeter:
    args = {
        "agent": agent(),
        "system_prompt": "private system",
        "messages": [{"role": "user", "content": "private user"}],
        "tools": [],
        "skills": [],
        "harness_name": "litellm",
        "loop_owner": "platform",
    }
    return metering.measure_request(**(args | overrides))


def test_full_tool_schema_counts_actual_content_not_tool_count():
    small = ToolSpec(name="same", description="short", input_schema={"type": "object"})
    large = small.model_copy(update={"input_schema": {"type": "object", "description": "real schema body " * 500}})
    first, second = measure(tools=[small]), measure(tools=[large])
    assert second.partitions["tools"]["tokens"] > first.partitions["tools"]["tokens"] + 1000
    assert second.total["tokens"] > first.total["tokens"]
    assert first.request_sha256 != second.request_sha256


def test_inline_skill_and_retrieval_are_exact_parts_without_double_count():
    prompt = "system\n\n<skill>actual skill body</skill>\n\nretrieved actual content"
    result = measure(
        system_prompt=prompt,
        system_parts=[
            ("system", "system\n\n"),
            ("skills", "<skill>actual skill body</skill>"),
            ("retrieval", "\n\nretrieved actual content"),
        ],
    )
    assert result.complete
    assert result.partitions["skills"]["tokens"] > 0
    assert result.partitions["retrieval"]["tokens"] > 0
    assert sum(p["serialized_characters"] for p in result.partitions.values()) == result.total["serialized_characters"]
    payload = json.dumps(result.payload())
    for secret in ("actual skill body", "retrieved actual content", "private user", "same"):
        assert secret not in payload


def test_skill_reference_is_not_counted_as_body(tmp_path: Path):
    skill = SkillDir(name="very-long-name" * 200, version="1", path=tmp_path)
    without, with_reference = measure(), measure(skills=[skill])
    assert with_reference.total == without.total
    assert with_reference.partitions["skills"]["tokens"] == 0


def test_progressively_loaded_skill_and_retrieval_tool_results_count_actual_contents():
    history = [
        {"role": "assistant", "tool_use": {"call_id": "s", "name": "load_skill", "input": {"name": "test"}}},
        {"role": "tool", "call_id": "s", "content": "actual skill body" * 80},
        {"role": "assistant", "tool_use": {"call_id": "r", "name": "knowledge.search", "input": {"q": "test"}}},
        {"role": "tool", "call_id": "r", "content": {"retrieved": "actual retrieval" * 90}},
    ]
    # This vector is supplied by trusted event replay; external tool-looking input
    # has no source override and remains history (covered by provenance tests).
    result = measure(messages=history, message_sources=["history", "skills", "history", "retrieval"])
    assert result.partitions["skills"]["tokens"] > 300
    assert result.partitions["retrieval"]["tokens"] > 300
    assert result.partitions["history"]["tokens"] > 0


def test_reasoning_and_serialized_tool_arguments_are_not_lost():
    history = [
        {
            "role": "assistant",
            "tool_use": {"call_id": "c", "name": "some.tool", "input": {"long": "x" * 600}},
            "reasoning": "reasoning text" * 100,
        }
    ]
    result = measure(messages=history)
    assert result.partitions["history"]["tokens"] > 600
    assert "reasoning text" not in json.dumps(result.payload())


@pytest.mark.parametrize("name,owner", [("claude-sdk", "platform"), ("goose", "harness"), ("stdio", "platform"), ("custom", "platform")])
def test_hidden_harness_context_is_unknown_and_cannot_bypass_budget(name, owner):
    result = measure(harness_name=name, loop_owner=owner)
    assert result.total["status"] == "unknown" and result.total["tokens"] is None
    assert not result.complete
    metering.enforce({}, result)  # Legacy unconstrained execution remains possible, visibly unknown.
    with pytest.raises(metering.ContextBudgetError) as exc:
        metering.enforce({"context_metering": {"max_input_tokens": 100000}}, result)
    assert exc.value.code == "CONTEXT_METERING_UNAVAILABLE"


def test_media_tokens_remain_unknown_instead_of_a_fabricated_fixed_cost():
    result = measure(messages=[{"role": "user", "content": [{"type": "image_ref", "ref": "artifact://" + "a" * 32}]}])
    assert result.total["tokens"] is None
    assert "media_tokenization_unknown" in result.unknown_reasons
    assert result.partitions["history"]["status"] == "unknown" and result.partitions["history"]["tokens"] is None
    with pytest.raises(metering.ContextBudgetError):
        metering.enforce({"context_metering": {"limits": {"history": 100000}}}, result)


def test_mismatched_system_provenance_never_silently_underreports():
    result = measure(system_prompt="full actual private prompt", system_parts=[("system", "part")])
    assert not result.complete and result.total["tokens"] is None
    assert result.partitions["system"]["serialized_characters"] == len("full actual private prompt")


@pytest.mark.parametrize(
    "raw",
    [
        True,
        {"max_input_tokens": True},
        {"max_input_tokens": 0},
        {"limits": {"typo": 1}},
        {"limits": {"tools": 1.5}},
        {"require_complete": "true"},
        {"unknown": 1},
    ],
)
def test_invalid_budget_does_not_fall_back_to_unlimited(raw):
    with pytest.raises(metering.ContextConfigError):
        metering.config_of({"context_metering": raw})


def test_part_budget_and_total_budget_reject_before_invocation_and_have_explicit_codes():
    result = measure(tools=[ToolSpec(name="tool", description="schema budget", input_schema={"description": "large " * 300})])
    for config, partition in [({"max_input_tokens": 1}, "total"), ({"limits": {"tools": 1}}, "tools")]:
        with pytest.raises(metering.ContextBudgetError) as exc:
            metering.enforce({"context_metering": config}, result)
        assert exc.value.code == "CONTEXT_INPUT_BUDGET_EXCEEDED"
        assert exc.value.details["partition"] == partition
        assert exc.value.details["used"] > exc.value.details["limit"]
    metering.enforce({"context_metering": {"max_input_tokens": result.total["tokens"]}}, result)


def test_mock_scope_is_explicitly_synthetic_not_a_provider_measurement():
    result = measure(harness_name="mock")
    assert result.scope == "synthetic-mock-adapter-input"
    assert result.total["status"] == "estimated"
    assert result.total["source"] == metering.ESTIMATOR
    assert result.payload()["provider_usage"] == "not-yet-reported"


async def test_meter_matches_actual_litellm_http_request_with_merged_tools_and_reasoning():
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/model/info":
            return httpx.Response(200, json={"data": []})
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
        )

    harness = LiteLLMHarness(LLMClient(transport=httpx.MockTransport(handler), max_retries=0))
    a = agent()
    system = "system\n<skill>body</skill>"
    messages = [
        {"role": "assistant", "content": "prior"},
        {"role": "assistant", "tool_use": {"call_id": "c", "name": "some.tool", "input": {"x": "a\nb"}}, "reasoning": "why"},
        {"role": "tool", "call_id": "c", "content": {"result": "实际内容"}},
        {"role": "user", "content": "next"},
    ]
    tools = [ToolSpec(name="some.tool", description="complete description", input_schema={"properties": {"x": {"type": "string"}}})]
    meter = measure(agent=a, system_prompt=system, messages=messages, tools=tools)
    spec = SessionSpec(
        run_id="m", agent_id=a.agent_id, agent_version=a.version, model_alias=a.model_alias, system_prompt=system, subject="human:test"
    )
    session = await harness.open_session(spec)
    try:
        events = [event async for event in harness.run_turn(session, TurnInput(messages=messages), tools, [], HookSet())]
        assert not any(isinstance(event, ErrorEvent) for event in events), events
        assert any(isinstance(event, TextEvent) and event.delta == "ok" for event in events)
    finally:
        await harness.interrupt(session, "m")
    assert len(captured) == 1
    payload = {key: captured[0][key] for key in ("messages", "tools")}
    actual_size = len(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    assert meter.total["serialized_characters"] == actual_size
    assert meter.total["tokens"] == (actual_size + 2) // 3
    assert captured[0]["messages"][1]["reasoning_content"] == "why"


async def test_assembler_preserves_exact_inline_skill_partition_without_config_size(tmp_path, monkeypatch):
    directory = tmp_path / "tiny"
    directory.mkdir()
    (directory / "SKILL.md").write_text("actual Skill body " * 80)
    skill = SkillDir(name="tiny", version="1", path=directory)

    async def discover(*args, **kwargs):
        return []

    monkeypatch.setattr(assembler, "load_skills", lambda refs: [skill])
    monkeypatch.setattr(assembler, "discover_core_tools", discover)
    a = agent({"skills_inline": True, "skills": [{"name": "tiny"}], "irrelevant_huge_metadata": "not model input" * 1000})
    a.system_prompt = "system with trailing spaces  \n"
    assembled = await assembler.assemble(a, "human:test")
    assert assembled.system_parts is not None
    assert "".join(text for _, text in assembled.system_parts) == assembled.system_prompt
    result = measure(agent=a, system_prompt=assembled.system_prompt, system_parts=assembled.system_parts, skills=assembled.skills)
    assert result.partitions["skills"]["tokens"] > 400
    assert result.partitions["system"]["tokens"] < 20
    assert result.total["tokens"] < 1000


def test_prefix_hash_binds_actual_prompt_and_full_schema_but_excludes_changing_history():
    first = measure(messages=[{"role": "user", "content": "first"}])
    second = measure(messages=[{"role": "user", "content": "second"}])
    assert first.request_sha256 != second.request_sha256
    assert first.stable_prefix_hash == second.stable_prefix_hash
    changed = measure(system_prompt="changed actual system")
    assert changed.stable_prefix_hash != first.stable_prefix_hash


def test_noncanonical_model_input_is_explicitly_rejected_without_exposing_content():
    with pytest.raises(metering.ContextConfigError, match="not canonical JSON"):
        measure(messages=[{"role": "user", "content": float("nan")}])


@pytest.mark.parametrize(
    "extra",
    [
        {"context": {"compaction": "llm"}},
        {"hooks": [{"point": "post_model", "name": "thinking_summary", "params": {"mode": "llm"}}]},
    ],
)
def test_constrained_profile_refuses_auxiliary_models_before_any_request(extra):
    with pytest.raises(metering.ContextConfigError, match="unmetered"):
        metering.config_of({"context_metering": {"max_input_tokens": 1000}, **extra})
    # Unconstrained legacy behavior remains visible as outside main-request meter scope.
    metering.config_of(extra)


def test_constrained_profile_allows_deterministic_summary_without_hidden_model_calls():
    result = metering.config_of(
        {
            "context_metering": {"max_input_tokens": 1000},
            "context": {"compaction": "truncate"},
            "hooks": [{"point": "post_model", "name": "thinking_summary", "params": {"mode": "truncate"}}],
        }
    )
    assert result.constrained


class _CountingMock(MockHarness):
    def __init__(self):
        super().__init__()
        self.invocations = 0
        self.auxiliary_calls = 0

    async def run_turn(self, session, turn, tools, skills, hooks):
        self.invocations += 1
        async for event in super().run_turn(session, turn, tools, skills, hooks):
            yield event


async def _runner_case(config, monkeypatch, hidden=False):
    model = _CountingMock()
    monkeypatch.setitem(registry._REGISTRY, "mock", model)
    if hidden:
        capabilities = model.capabilities()
        monkeypatch.setattr(
            model, "capabilities", lambda: capabilities.model_copy(update={"name": "native-hidden", "loop_owner": "harness"})
        )

    async def summary_spy(*args, **kwargs):
        model.auxiliary_calls += 1
        raise AssertionError("unmetered auxiliary model must never run")

    monkeypatch.setattr(runner.compact, "_llm_summary", summary_spy)

    async def assemble(*args, **kwargs):
        return assembler.Assembled("actual system " * 100, [], [], report={"tools": []})

    monkeypatch.setattr(runner, "assemble", assemble)
    a = agent(config)
    a.agent_id, a.harness, a.status = "meter-" + uuid.uuid4().hex[:10], "mock", "published"
    async with db.SessionLocal() as session:
        session.add(a)
        await session.commit()
    messages = [{"role": "user", "content": "actual user message"}]
    if config.get("context", {}).get("compaction") == "llm":
        messages = [{"role": "user", "content": "old actual context " * 300}, {"role": "assistant", "content": "old answer"}, *messages]
    run_id = await runner.create_run(a, "human:meter", None, initial_messages=messages)
    events = [event async for event in runner.drive(run_id, a, "human:meter", messages)]
    async with db.SessionLocal() as session:
        ledger = await EventLog(session).list(run_id)
        run = await session.get(db.Run, run_id)
        assert run is not None
        state = run.state
    return model, events, ledger, state


@pytest.mark.parametrize(
    "config,code",
    [
        ({"context_metering": {"max_input_tokens": 1}}, "CONTEXT_INPUT_BUDGET_EXCEEDED"),
        (
            {"context_metering": {"max_input_tokens": 10000}, "context": {"compaction": "llm", "history_budget_tokens": 256}},
            "CONTEXT_METERING_CONFIG_INVALID",
        ),
        (
            {
                "context_metering": {"max_input_tokens": 10000},
                "hooks": [{"point": "post_model", "name": "thinking_summary", "params": {"mode": "llm"}}],
            },
            "CONTEXT_METERING_CONFIG_INVALID",
        ),
    ],
)
async def test_runner_constrained_profile_blocks_before_any_model_invocation(config, code, monkeypatch):
    model, events, ledger, state = await _runner_case(config, monkeypatch)
    assert model.invocations == 0 and model.auxiliary_calls == 0
    assert state == "failed"
    assert any(isinstance(event, ErrorEvent) and event.code == code for event in events)
    assert not any(event.type == RunEventType.MODEL_REQUEST for event in ledger)
    assert any(event.type == RunEventType.RUN_ERROR and event.payload["code"] == code for event in ledger)


async def test_runner_records_actual_request_meter_and_allows_budget_compliant_model(monkeypatch):
    model, events, ledger, state = await _runner_case({"context_metering": {"max_input_tokens": 10000}}, monkeypatch)
    assert model.invocations == 1
    assert state == "completed"
    assert not any(isinstance(event, ErrorEvent) for event in events)
    request = next(event for event in ledger if event.type == RunEventType.MODEL_REQUEST)
    meter = request.payload["context_metering"]
    assert meter["schema"] == metering.SCHEMA
    assert meter["total"]["status"] == "estimated"
    assert meter["partitions"]["system"]["tokens"] > 400
    assert meter["input_mutated"] is False and meter["truncated"] == []
    assert "actual system" not in json.dumps(meter)


async def test_runner_unknown_native_context_cannot_pass_a_numeric_budget(monkeypatch):
    model, events, ledger, state = await _runner_case({"context_metering": {"max_input_tokens": 10000}}, monkeypatch, hidden=True)
    assert model.invocations == 0 and state == "failed"
    assert any(isinstance(event, ErrorEvent) and event.code == "CONTEXT_METERING_UNAVAILABLE" for event in events)
    assert not any(event.type == RunEventType.MODEL_REQUEST for event in ledger)
    initial = next(event for event in ledger if event.type == RunEventType.CONTEXT_ASSEMBLED)
    assert initial.payload["total"]["tokens"] is None


def test_later_tool_declaration_cannot_reclassify_earlier_history_as_retrieval():
    result = measure(
        messages=[
            {"role": "tool", "call_id": "later", "content": "earlier history" * 100},
            {"role": "assistant", "tool_use": {"call_id": "later", "name": "knowledge.search", "input": {}}},
        ]
    )
    assert result.partitions["retrieval"]["tokens"] == 0
    assert result.partitions["history"]["tokens"] > 400
