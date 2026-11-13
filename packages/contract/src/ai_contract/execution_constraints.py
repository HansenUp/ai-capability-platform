"""Shared saved-snapshot validation without depending on either service."""

from typing import Any

from ai_contract import context_budget, execution_limits, output_schema


def validate_config(config: dict[str, Any]) -> None:
    context_budget.config_of(config)
    execution_limits.config_of(config)
    output_schema.config_of(config)
