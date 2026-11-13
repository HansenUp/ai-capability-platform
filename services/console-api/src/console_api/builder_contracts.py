"""Executable B0 Builder contracts; deliberately no authorization or action dispatcher.

Schemas validate shape, not resource access. Existing Console ADMIN/assignment,
terminal-token checks, immutable versions and formal quality gates remain mandatory.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_contract.execution_constraints import validate_config


def canonical_json(value: Any) -> str:
    """Canonical JSON with exact JSON types, finite numbers and string object keys."""
    def check(item: Any) -> None:
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("JSON object keys must be strings")
            for child in item.values():
                check(child)
        elif type(item) is list:
            for child in item:
                check(child)
        elif item is not None and type(item) not in (str, int, float, bool):
            raise ValueError("value must contain only JSON types")
    check(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def payload_digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class BuilderAction(str, Enum):
    DISCOVER = "discover"
    READ_DRAFT = "read_draft"
    PROPOSE = "propose"
    VALIDATE_DRAFT = "validate_draft"
    SAVE_DRAFT = "save_draft"
    DEBUG_DRAFT = "debug_draft"
    CAPTURE_CASE = "capture_case"
    RUN_REGRESSION = "run_regression"
    PUBLISH = "publish"


@dataclass(frozen=True)
class ActionContract:
    stage: str
    effect: str
    confirmation_required: bool
    revision_required: bool
    prerequisites: tuple[str, ...]
    dispatcher_available: bool = False


ACTION_REGISTRY = MappingProxyType({
    BuilderAction.DISCOVER: ActionContract("B1", "read", False, False, ("current_user", "tenant", "resource_authorization", "existing_version_catalog_scope")),
    BuilderAction.READ_DRAFT: ActionContract("B1", "read", False, False, ("current_user", "tenant", "ADMIN", "agent_assignment")),
    BuilderAction.PROPOSE: ActionContract("B1", "proposal_only", False, True, ("current_user", "tenant", "ADMIN", "agent_assignment_or_create")),
    BuilderAction.VALIDATE_DRAFT: ActionContract("B1", "read", False, True, ("current_user", "tenant", "ADMIN", "agent_assignment_or_create", "resource_authorization")),
    BuilderAction.SAVE_DRAFT: ActionContract("B1", "write", True, True, ("current_user", "tenant", "ADMIN", "agent_assignment_or_create", "terminal_token_for_resources", "persistent_receipt")),
    BuilderAction.DEBUG_DRAFT: ActionContract("B2", "execution", True, True, ("current_user", "tenant", "ADMIN", "agent_assignment", "terminal_token", "tool_approval", "execution_budget")),
    BuilderAction.CAPTURE_CASE: ActionContract("B2", "write", True, True, ("current_user", "tenant", "ADMIN", "agent_assignment", "source_authorization", "explicit_capture", "persistent_receipt")),
    BuilderAction.RUN_REGRESSION: ActionContract("B2", "execution", True, True, ("current_user", "tenant", "ADMIN", "agent_assignment", "frozen_dataset", "fresh_tool_approval", "persistent_receipt")),
    BuilderAction.PUBLISH: ActionContract("B2", "write", True, True, ("current_user", "tenant", "ADMIN", "agent_assignment", "formal_quality_gate", "immutable_snapshot", "persistent_receipt")),
})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DraftPayload(_Strict):
    """Full replacement payload, matching existing draft defaults; not a merge patch.

    Config extensions remain opaque JSON and are never silently dropped. Resource,
    RAG, model and ownership authorization must still run in the application service.
    """
    system_prompt: str = ""
    model_alias: str = Field(default="default-chat", min_length=1, max_length=64)
    harness: str | None = Field(default=None, max_length=32)
    config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_config_contract(self) -> DraftPayload:
        canonical_json(self.config)
        validate_config(self.config)
        return self


class _Discovery(_Strict):
    kind: str = Field(pattern=r"^(all|models|tools|skills|resources)$", default="all")


class _Empty(_Strict):
    pass


class _Debug(_Strict):
    message: str = Field(min_length=1, max_length=32768)


class _Capture(_Strict):
    run_id: str = Field(min_length=1, max_length=128)
    dataset_id: str = Field(min_length=1, max_length=128)


class _Regression(_Strict):
    dataset_id: str = Field(min_length=1, max_length=128)
    dataset_version: str = Field(min_length=1, max_length=128)


class _Publish(_Strict):
    quality_report_ref: str = Field(min_length=1, max_length=128)
    expected_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    canary_percent: int = Field(ge=0, le=100)


_ARGUMENT_MODELS = {
    BuilderAction.DISCOVER: _Discovery,
    BuilderAction.READ_DRAFT: _Empty,
    BuilderAction.PROPOSE: DraftPayload,
    BuilderAction.VALIDATE_DRAFT: DraftPayload,
    BuilderAction.SAVE_DRAFT: DraftPayload,
    BuilderAction.DEBUG_DRAFT: _Debug,
    BuilderAction.CAPTURE_CASE: _Capture,
    BuilderAction.RUN_REGRESSION: _Regression,
    BuilderAction.PUBLISH: _Publish,
}


class BuilderToolCall(_Strict):
    action: BuilderAction
    request_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    expected_revision: int | None = Field(default=None, ge=0)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def action_from_wire(cls, value: Any) -> Any:
        if isinstance(value, dict) and type(value.get("action")) is str:
            value = {**value, "action": BuilderAction(value["action"])}
        return value

    @model_validator(mode="after")
    def validate_action_contract(self) -> BuilderToolCall:
        if ACTION_REGISTRY[self.action].revision_required and self.expected_revision is None:
            raise ValueError("expected_revision is mandatory; 0 means create-only")
        canonical_json(self.arguments)
        _ARGUMENT_MODELS[self.action].model_validate(self.arguments)
        return self

    def canonical_payload(self) -> dict[str, Any]:
        """Bind the entire envelope; defaults/extension keys are not rewritten."""
        return self.model_dump(mode="json")


def parse_tool_call(value: dict[str, Any]) -> BuilderToolCall:
    if type(value) is not dict:
        raise ValueError("tool boundary requires a raw JSON object")
    return BuilderToolCall.model_validate(value)
