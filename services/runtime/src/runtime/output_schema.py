"""Runtime delivery barrier for strict structured output.

A whole model turn is inspected before the runner can persist or stream its text.
Tool turns keep tool calls but discard explanatory text/thinking. Native-owned
loops are unsupported because their internal delivery cannot be controlled here.
"""
from __future__ import annotations

import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any, cast

from ai_contract import DoneEvent, ErrorEvent, Event, TextEvent, ThinkingEvent, ToolUseEvent, UsageEvent
from ai_contract.output_schema import (
    MAX_OUTPUT_BYTES,
    MAX_OUTPUT_EVENTS,
    OutputContract,
    OutputSchemaError,
    config_of,
    validate_output,
)

__all__ = ["OutputContract", "OutputSchemaError", "config_of", "validate_harness", "guard_turn"]


@dataclass
class TurnValidation:
    status: str = "pending"


def validate_harness(contract: OutputContract | None, harness: Any) -> None:
    if contract is not None and harness.capabilities().loop_owner != "platform":
        raise OutputSchemaError("OUTPUT_SCHEMA_UNSUPPORTED", "strict output requires a platform-owned model loop")


async def guard_turn(
    events: AsyncIterator[Event], contract: OutputContract | None, run_id: str, outcome: TurnValidation | None = None
) -> AsyncGenerator[Event, None]:
    outcome = outcome if outcome is not None else TurnValidation()
    if contract is None:
        async with aclosing(cast(AsyncGenerator[Event, None], events)) as source:
            async for event in source:
                yield event
        return
    held: list[Event] = []
    parts: list[str] = []
    usages: list[UsageEvent] = []
    done: DoneEvent | None = None
    tool_calls = False
    size = 0
    count = 0
    failure: OutputSchemaError | None = None
    try:
        async with aclosing(cast(AsyncGenerator[Event, None], events)) as source:
            async for event in source:
                count += 1
                if count > MAX_OUTPUT_EVENTS:
                    raise OutputSchemaError("OUTPUT_TOO_LARGE", "strict output exceeds the event buffer limit")
                if isinstance(event, ThinkingEvent):
                    # Do not let unvalidated text escape through a thinking side channel.
                    continue
                if isinstance(event, ErrorEvent):
                    raise OutputSchemaError("OUTPUT_MODEL_ERROR", "model reported an error before strict output validation")
                if isinstance(event, DoneEvent):
                    done = event
                    break
                if isinstance(event, UsageEvent):
                    usages.append(event)
                    if len(usages) > 1:
                        raise OutputSchemaError("OUTPUT_PROTOCOL_INVALID", "strict output requires one terminal usage event")
                elif isinstance(event, (TextEvent, ToolUseEvent)):
                    if usages:
                        raise OutputSchemaError("OUTPUT_PROTOCOL_INVALID", "model content arrived after terminal usage")
                    if isinstance(event, TextEvent):
                        parts.append(event.delta)
                        size += len(event.delta.encode("utf-8"))
                    else:
                        tool_calls = True
                        size += len(json.dumps(event.input, ensure_ascii=False, allow_nan=False).encode("utf-8"))
                    if size > MAX_OUTPUT_BYTES:
                        raise OutputSchemaError("OUTPUT_TOO_LARGE", "strict output exceeds 256 KiB")
                held.append(event)
        if done is None:
            raise OutputSchemaError("OUTPUT_PROTOCOL_INVALID", "model turn ended without a completion event")
        if done.stop_reason == "cancelled":
            outcome.status = "cancelled"
            for usage in usages:
                yield usage
            yield done
            return
        if len(usages) != 1:
            raise OutputSchemaError("OUTPUT_PROTOCOL_INVALID", "strict output requires exactly one usage event per model turn")
        if tool_calls:
            if done.stop_reason != "tool_use":
                raise OutputSchemaError("OUTPUT_PROTOCOL_INVALID", "tool calls require a tool_use completion")
        else:
            validate_output(contract, "".join(parts), done.stop_reason)
        outcome.status = "tool_turn" if tool_calls else "passed"
    except OutputSchemaError as exc:
        failure = exc
    except Exception:
        # Adapter exceptions can embed output fragments; keep them outside public events/trace.
        failure = OutputSchemaError("OUTPUT_PROTOCOL_INVALID", "model turn could not be validated")
    if failure is not None:
        outcome.status = "failed"
        yield ErrorEvent(code=failure.code, message=str(failure))
        # Preserve actual provider usage where available; never invent missing usage.
        if len(usages) == 1:
            yield usages[0]
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    for event in held:
        if tool_calls and isinstance(event, TextEvent):
            continue
        yield event
    assert done is not None
    yield done
