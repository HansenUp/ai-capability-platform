"""Shared strict Agent concurrency configuration contract."""

from __future__ import annotations

from typing import Any


class ExecutionLimitsConfigError(ValueError):
    """The published/saved execution constraint is malformed."""


def config_of(config: dict[str, Any] | None) -> int | None:
    """Strict opt-in, preserving unlimited legacy configurations."""
    config = config or {}
    if "execution_limits" not in config:
        return None
    value = config["execution_limits"]
    if not isinstance(value, dict) or set(value) - {"max_concurrent_runs"}:
        raise ExecutionLimitsConfigError("execution_limits must contain only max_concurrent_runs")
    if "max_concurrent_runs" not in value:
        return None
    limit = value["max_concurrent_runs"]
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ExecutionLimitsConfigError("max_concurrent_runs must be an integer from 1 to 1000")
    return limit
