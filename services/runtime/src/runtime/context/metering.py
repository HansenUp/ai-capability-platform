"""Per-request context provenance and explicit pre-model budgets.

Counts are estimates of the actual logical request, never configuration size or a tool count.
For LiteLLM this uses its real OpenAI conversion; native/internal contexts remain unknown.
The safe ledger payload contains no prompts, tool schemas, Skill text, or retrieved content.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Literal

from ai_contract import SkillDir, ToolSpec
from ai_contract.context_budget import ContextConfigError as ContextConfigError
from ai_contract.context_budget import ContextLimits
from ai_contract.context_budget import config_of as validate_budget
from runtime.llm.client import to_openai_messages, to_openai_tools
from runtime.state.db import AgentVersion

PARTITIONS = ("system", "skills", "tools", "retrieval", "history", "memory", "framing")
SCHEMA = "actual-request-context-v1"
ESTIMATOR = "serialized-unicode-ceil-div3-v1"
Measurement = Literal["measured", "estimated", "unknown"]
MAX_LIMIT = 2_000_000


class ContextBudgetError(ValueError):
    def __init__(self, code: str, message: str, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.code, self.details = code, details


@dataclass(frozen=True)
class RequestMeter:
    complete: bool
    scope: str
    request_sha256: str
    stable_prefix_hash: str
    partitions: dict[str, dict[str, Any]]
    total: dict[str, Any]
    unknown_reasons: tuple[str, ...]

    def payload(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "scope": self.scope,
            "complete": self.complete,
            "request_sha256": self.request_sha256,
            "stable_prefix_hash": self.stable_prefix_hash,
            "total": dict(self.total),
            "partitions": {key: dict(value) for key, value in self.partitions.items()},
            "unknown_reasons": list(self.unknown_reasons),
            "partition_rounding": "independent-ceil; total is estimated from the complete request",
            "provider_usage": "not-yet-reported",
            "truncated": [],  # Observation never silently truncates the actual request.
            "input_mutated": False,
        }


def _json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ContextConfigError("model context is not canonical JSON") from exc


def _estimate(characters: int) -> int:
    return (characters + 2) // 3


def _media(value: Any) -> bool:
    if isinstance(value, dict):
        if value.get("type") in {"image_ref", "image_url", "input_image", "input_audio", "audio", "file", "video"}:
            return True
        return any(_media(v) for v in value.values())
    if isinstance(value, list):
        return any(_media(v) for v in value)
    return False


def _validated_sources(messages: list[dict[str, Any]], sources: list[str] | None) -> list[str]:
    """Sources are supplied by event replay, never inferred from caller-controlled messages."""
    if sources is None:
        return ["history"] * len(messages)
    if len(sources) != len(messages) or any(
        not isinstance(source, str)
        or source not in {"history", "skills", "retrieval"}
        or (source != "history" and message.get("role") != "tool")
        for message, source in zip(messages, sources, strict=True)
    ):
        raise ContextConfigError("context message provenance mismatch")
    return list(sources)


def measure_request(
    *,
    agent: AgentVersion,
    system_prompt: str,
    messages: list[dict[str, Any]],
    tools: list[ToolSpec],
    skills: list[SkillDir],
    harness_name: str,
    loop_owner: str,
    system_parts: list[tuple[str, str]] | None = None,
    message_sources: list[str] | None = None,
) -> RequestMeter:
    """Measure the exact arguments about to reach run_turn, after compaction/discovery.

    system_parts must concatenate byte-for-byte to system_prompt. SkillDir names/path sizes
    are never counted as Skill body; only inline or actually read body enters the request.
    Mock has a synthetic adapter-input scope. Hidden/native harness input is unknown even
    when its platform-visible input can be estimated. Media is never converted to a fake
    fixed token number. Estimates include complete tool schemas and translated reasoning.
    message_sources must come from invariant.rebuild_messages event replay. Without it,
    every external message remains history, even if it claims to be a tool result.
    """
    del skills  # Native directories do not prove their body was actually sent to a model.
    reasons: list[str] = []
    logical_scope = "openai-logical-input" if harness_name == "litellm" else "synthetic-mock-adapter-input"
    if harness_name not in {"litellm", "mock"} or loop_owner != "platform":
        reasons.append("harness_internal_context_not_observed")
        logical_scope = "platform-visible-input-only"
    if _media(messages):
        reasons.append("media_tokenization_unknown")
    chars = {partition: 0 for partition in PARTITIONS}
    parts = system_parts if system_parts is not None else [("system", system_prompt)]
    if (
        any(
            not isinstance(part, tuple)
            or len(part) != 2
            or part[0] not in {"system", "skills", "retrieval", "memory"}
            or not isinstance(part[1], str)
            for part in parts
        )
        or "".join(part[1] for part in parts) != system_prompt
    ):
        reasons.append("system_partition_provenance_mismatch")
        parts = [("system", system_prompt)]
    for name, text in parts:
        # JSON escaping is part of the actually serialized logical request; no fake Skill duplication.
        chars[name] += len(_json(text)) - 2
    converted_messages = to_openai_messages(messages)
    sources = _validated_sources(messages, message_sources)
    # OpenAI conversion may merge assistant messages, but preserves tool-result order 1:1.
    tool_sources = iter(source for message, source in zip(messages, sources, strict=True) if message.get("role") == "tool")
    media_partitions: set[str] = set()
    for message in converted_messages:
        partition = "history"
        if message.get("role") == "tool":
            partition = next(tool_sources)
        chars[partition] += len(_json(message))
        if _media(message):
            media_partitions.add(partition)
    wire_messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + converted_messages
    wire: dict[str, Any] = {"messages": wire_messages}
    if tools:
        wire["tools"] = to_openai_tools(tools)
        chars["tools"] = len(_json(wire["tools"]))
    wire_text = _json(wire)
    chars["framing"] = len(wire_text) - sum(chars.values())
    if chars["framing"] < 0:
        raise ContextConfigError("context partition accounting mismatch")
    partitions = {
        name: {
            "status": "estimated",
            "tokens": _estimate(value),
            "source": ESTIMATOR,
            "serialized_characters": value,
        }
        for name, value in chars.items()
    }
    for name in media_partitions:
        partitions[name].update(
            status="unknown", tokens=None, source="media-tokenization-unknown", observed_text_estimate=_estimate(chars[name])
        )
    complete = not reasons
    total: dict[str, Any] = {
        "status": "estimated" if complete else "unknown",
        "tokens": _estimate(len(wire_text)) if complete else None,
        "source": ESTIMATOR if complete else "incomplete-model-input",
        "observed_text_estimate": _estimate(len(wire_text)),
        "serialized_characters": len(wire_text),
    }
    # Version, model alias, complete schema and every observed input value bind this observation.
    binding = {
        "agent_id": agent.agent_id,
        "agent_version": agent.version,
        "model_alias": agent.model_alias,
        "harness": harness_name,
        "wire": wire,
    }
    prefix = {"system_prompt": system_prompt, "tools": wire.get("tools", [])}
    return RequestMeter(
        complete,
        logical_scope,
        hashlib.sha256(_json(binding).encode()).hexdigest(),
        hashlib.sha256(_json(prefix).encode()).hexdigest(),
        partitions,
        total,
        tuple(reasons),
    )


def config_of(config: dict[str, Any] | None) -> ContextLimits:
    result = validate_budget(config)
    if result.constrained:
        context = (config or {}).get("context") or {}
        if not isinstance(context, dict):
            raise ContextConfigError("context must be an object")
        if context.get("compaction", "truncate") == "llm":
            raise ContextConfigError("constrained context profile does not support unmetered LLM compaction; use truncate or off")
        # The existing hook registry is the authoritative source of auxiliary-model behavior.
        from runtime.guard.hooks import BUILTINS, HookConfigError, parse_hooks

        try:
            hook_specs = parse_hooks((config or {}).get("hooks"))
        except HookConfigError as exc:
            raise ContextConfigError("invalid hooks in constrained context profile") from exc
        if any(BUILTINS[spec.name].calls_model(spec.params) for spec in hook_specs):
            raise ContextConfigError("constrained context profile does not support unmetered model-calling hooks")
    return result


def enforce(config: dict[str, Any] | None, meter: RequestMeter) -> None:
    limits = config_of(config)
    if limits.constrained and not meter.complete:
        raise ContextBudgetError(
            "CONTEXT_METERING_UNAVAILABLE",
            "complete context measurement unavailable; model invocation blocked",
            {"unknown_reasons": list(meter.unknown_reasons), "request_sha256": meter.request_sha256},
        )
    observations = []
    if limits.max_input_tokens is not None:
        observations.append(("total", meter.total["tokens"], limits.max_input_tokens))
    observations.extend((name, meter.partitions[name]["tokens"], limit) for name, limit in limits.limits.items())
    for name, used, limit in observations:
        if used > limit:
            raise ContextBudgetError(
                "CONTEXT_INPUT_BUDGET_EXCEEDED",
                "context input budget exceeded; model invocation blocked",
                {"partition": name, "used": used, "limit": limit, "measurement": "estimated", "request_sha256": meter.request_sha256},
            )


def measure_local_generation(*, agent: AgentVersion, parts: list[tuple[str, str]]) -> RequestMeter:
    """Observe the actual locked ChatML input, before local generation; still a token estimate."""
    if any(name not in PARTITIONS or not isinstance(text, str) for name, text in parts):
        raise ContextConfigError("invalid local generation input partitions")
    prompt = "".join(text for _, text in parts)
    chars = {name: sum(len(text) for key, text in parts if key == name) for name in PARTITIONS}
    partitions = {
        name: {"status": "estimated", "tokens": _estimate(count), "source": ESTIMATOR, "serialized_characters": count}
        for name, count in chars.items()
    }
    binding = {"agent_id": agent.agent_id, "agent_version": agent.version, "input": prompt}
    prefix = "".join(text for name, text in parts if name == "system")
    return RequestMeter(
        True, "local-gguf-chatml-input", hashlib.sha256(_json(binding).encode()).hexdigest(),
        hashlib.sha256(prefix.encode()).hexdigest(), partitions,
        {"status": "estimated", "tokens": _estimate(len(prompt)), "source": ESTIMATOR,
         "observed_text_estimate": _estimate(len(prompt)), "serialized_characters": len(prompt)}, (),
    )
