"""Shared strict shape validation for actual-input context budgets."""
from dataclasses import dataclass
from typing import Any

PARTITIONS = ("system", "skills", "tools", "retrieval", "history", "memory", "framing")
MAX_LIMIT = 2_000_000
class ContextConfigError(ValueError):
    code = "CONTEXT_METERING_CONFIG_INVALID"
@dataclass(frozen=True)
class ContextLimits:
    max_input_tokens: int | None
    limits: dict[str, int]
    require_complete: bool

    @property
    def constrained(self) -> bool:
        return self.max_input_tokens is not None or bool(self.limits) or self.require_complete


def config_of(config: dict[str, Any] | None) -> ContextLimits:
    """Validate optional context_metering; no truncation or silent fallback on bad budgets."""
    config = config or {}
    if "context_metering" not in config:
        return ContextLimits(None, {}, False)
    raw = config["context_metering"]
    if not isinstance(raw, dict) or set(raw) - {"max_input_tokens", "limits", "require_complete"}:
        raise ContextConfigError("context_metering must contain only max_input_tokens, limits, require_complete")
    maximum = raw.get("max_input_tokens")
    limits = raw.get("limits", {})
    complete = raw.get("require_complete", False)
    if "max_input_tokens" in raw and (type(maximum) is not int or not 1 <= maximum <= MAX_LIMIT):
        raise ContextConfigError("context_metering.max_input_tokens must be an integer in 1..2000000")
    if not isinstance(complete, bool):
        raise ContextConfigError("context_metering.require_complete must be boolean")
    if not isinstance(limits, dict) or set(limits) - set(PARTITIONS):
        raise ContextConfigError("context_metering.limits contains an unknown partition")
    for name, value in limits.items():
        if type(value) is not int or not 1 <= value <= MAX_LIMIT:
            raise ContextConfigError(f"context_metering.limits.{name} must be an integer in 1..2000000")
    return ContextLimits(maximum, dict(limits), complete)
