"""Tool selection semantics shared with the existing assembler's declaration.

Omission remains the legacy echo default. This helper never changes a config,
discovers a tool, grants permission, or broadens quality execution support.
"""
from dataclasses import dataclass

from fastapi import HTTPException


class ToolConfigurationError(HTTPException):
    def __init__(self, code: str):
        self.code = code
        super().__init__(409, "quality regression interactive context is unsupported")


@dataclass(frozen=True)
class Selection:
    mode: str
    names: tuple[str, ...]


def resolve(config: dict) -> Selection:
    if "tools" not in config:
        return Selection("inherit_default", ("echo",))
    value = config["tools"]
    if (type(value) is not list or any(type(name) is not str or not name.strip() for name in value)
            or len(value) != len(set(value))):
        raise ToolConfigurationError("QUALITY_TOOLS_INVALID")
    return Selection("none" if not value else "selected", tuple(value))


def require_plain_text(config: dict) -> None:
    selected = resolve(config)
    if selected.mode == "inherit_default":
        raise ToolConfigurationError("QUALITY_TOOLS_INHERITED_DEFAULT")
    if selected.mode == "selected":
        raise ToolConfigurationError("QUALITY_TOOLS_SELECTED_UNSUPPORTED")


def next_action(code: str) -> str:
    return {
        "QUALITY_TOOLS_INHERITED_DEFAULT": "select_no_tools_and_save_new_candidate",
        "QUALITY_TOOLS_SELECTED_UNSUPPORTED": "configure_supported_tool_quality_or_select_no_tools",
        "QUALITY_TOOLS_INVALID": "correct_tool_selection_and_save_new_candidate",
    }[code]
