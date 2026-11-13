"""Typed proposal operations. Pure transformation; never grants or executes access."""
from __future__ import annotations

import json
import math
from copy import deepcopy
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FORBIDDEN = {"__proto__", "constructor", "prototype"}
DEFAULT_DRAFT = {"system_prompt": "", "model_alias": "default-chat", "harness": None, "config": {"tools": []}}
PROFILE_WRITES = [("model_alias",), ("harness",), ("config", "data_class"),
                  ("config", "tools"), ("config", "local_generation")]


def safe_json(value: Any, depth: int = 0) -> None:
    if depth > 12:
        raise ValueError("patch value nesting exceeds budget")
    if type(value) is dict:
        if any(type(key) is not str or key in FORBIDDEN for key in value):
            raise ValueError("unsafe patch object key")
        for child in value.values():
            safe_json(child, depth + 1)
    elif type(value) is list:
        for child in value:
            safe_json(child, depth + 1)
    elif type(value) is float and not math.isfinite(value):
        raise ValueError("finite JSON numbers required")
    elif value is not None and type(value) not in (str, bool, int, float):
        raise ValueError("plain JSON patch value required")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PathOperation(Strict):
    path: list[str] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def safe_path(self):
        if any(not p or len(p) > 128 or p in FORBIDDEN for p in self.path):
            raise ValueError("unsafe patch path")
        if self.path[0] == "config":
            if len(self.path) < 2:
                raise ValueError("config root cannot be replaced")
        elif self.path[0] not in {"system_prompt", "model_alias", "harness"} or len(self.path) != 1:
            raise ValueError("patch path outside draft")
        return self


class SetOperation(PathOperation):
    op: Literal["set"]
    value: Any

    @model_validator(mode="after")
    def safe_value(self):
        safe_json(self.value)
        return self


class RemoveOperation(PathOperation):
    op: Literal["remove"]

    @model_validator(mode="after")
    def config_only(self):
        if self.path[0] != "config":
            raise ValueError("required draft field cannot be removed")
        return self


class ReplaceOperation(PathOperation):
    op: Literal["replace"]
    value: dict[str, Any]

    @model_validator(mode="after")
    def config_object(self):
        if self.path[0] != "config":
            raise ValueError("replace requires a config child object")
        safe_json(self.value)
        return self


class ReplaceValueOperation(PathOperation):
    """v3: replace any existing config child value, without merging or deleting."""
    op: Literal["replace"]
    value: Any

    @model_validator(mode="after")
    def existing_config_value(self):
        if self.path[0] != "config":
            raise ValueError("replace requires a config child field")
        safe_json(self.value)
        return self


class ProfileOperation(Strict):
    op: Literal["apply_model_profile"]
    profile_id: str = Field(min_length=1, max_length=128)


Operation = Annotated[SetOperation | RemoveOperation | ReplaceOperation | ProfileOperation, Field(discriminator="op")]


class PatchPlan(Strict):
    decision: Literal["propose", "clarify", "refuse"]
    operations: list[Operation] = Field(max_length=16)
    question: str | None = Field(max_length=1000)

    @model_validator(mode="after")
    def shape(self):
        if self.decision == "propose":
            if not self.operations or self.question is not None:
                raise ValueError("proposal requires operations and no question")
        elif self.operations or (self.decision == "refuse" and self.question is not None):
            raise ValueError("non-proposal cannot write")
        elif self.decision == "clarify" and (not self.question or not self.question.strip()):
            raise ValueError("clarification requires a question")
        return self


OperationV3 = Annotated[SetOperation | RemoveOperation | ReplaceValueOperation | ProfileOperation, Field(discriminator="op")]


class PatchPlanV3(PatchPlan):
    operations: list[OperationV3] = Field(max_length=16)

    @model_validator(mode="after")
    def json_budget(self):
        value = self.model_dump(mode="python")
        safe_json(value)
        if len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()) > 10000:
            raise ValueError("patch exceeds JSON byte budget")
        return self


class ReplaceConfigOperation(Strict):
    """v4 only: replace the full config object, without implicit cleanup."""
    op: Literal["replace_config"]
    value: dict[str, Any]

    @model_validator(mode="after")
    def safe_value(self):
        safe_json(self.value)
        return self


OperationV4 = Annotated[SetOperation | RemoveOperation | ReplaceValueOperation | ProfileOperation | ReplaceConfigOperation,
                        Field(discriminator="op")]


class PatchPlanV4(PatchPlanV3):
    operations: list[OperationV4] = Field(max_length=16)


def overlap(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    return a[:len(b)] == b or b[:len(a)] == a


def merge(old: Any, new: Any) -> Any:
    if type(new) is dict:
        result = deepcopy(old) if type(old) is dict else {}
        for key, value in new.items():
            result[key] = merge(result.get(key), value)
        return result
    return deepcopy(new)


def profile_compatible(draft: dict[str, Any], profile: dict[str, Any]) -> bool:
    """Only the existing standalone execution contract, without silent cleanup."""
    config = draft["config"]
    if config.get("data_class", "public") != "public":
        return False
    if config.get("tools", []) != []:
        return False
    if any(key in config for key in ("rag", "synthetic_rag", "retrieval_config", "knowledge", "retrieval",
                                    "draft_tools", "quality_tools", "draft_lifecycle", "quality_governed")):
        return False
    if any(config.get(key) for key in ("skills", "resource_mounts", "hooks", "model_versions", "user_input",
                                     "discovery", "summaries")):
        return False
    if "local_generation" in config and config["local_generation"] != profile["config"]["local_generation"]:
        return False
    return True


def apply(plan: PatchPlan | PatchPlanV3 | PatchPlanV4, baseline: dict[str, Any] | None, profiles: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Validate all writes, then apply on a private copy; caller validates final Draft."""
    if plan.decision != "propose":
        raise ValueError("only proposals have a draft")
    source = deepcopy(baseline if baseline is not None else DEFAULT_DRAFT)
    # Baseline is the caller's validated Draft. Forbidden-key checks apply only
    # to new model writes; opaque existing extensions must remain untouched.
    observed = {p["profile_id"]: p for p in (profiles or [])}
    writes: list[tuple[str, ...]] = []
    profile_count = 0
    for operation in plan.operations:
        if isinstance(operation, ProfileOperation):
            profile_count += 1
            profile = observed.get(operation.profile_id)
            if profile_count > 1 or profile is None or not profile_compatible(source, profile):
                raise ValueError("profile unavailable or baseline requires explicit cleanup")
            paths = PROFILE_WRITES
        elif isinstance(operation, ReplaceConfigOperation):
            paths = [("config",)]
        else:
            paths = [tuple(operation.path)]
        for path in paths:
            if any(overlap(path, previous) for previous in writes):
                raise ValueError("overlapping patch writes")
            writes.append(path)
    result = deepcopy(source)
    for operation in plan.operations:
        if isinstance(operation, ProfileOperation):
            profile = observed[operation.profile_id]
            result["model_alias"], result["harness"] = profile["model_alias"], profile["harness"]
            for key, value in profile["config"].items():
                result["config"][key] = deepcopy(value)
            continue
        if isinstance(operation, ReplaceConfigOperation):
            result["config"] = deepcopy(operation.value)
            continue
        node = result
        for segment in operation.path[:-1]:
            if segment not in node and isinstance(operation, SetOperation):
                node[segment] = {}
            if type(node.get(segment)) is not dict:
                raise ValueError("patch path traverses missing or non-object value")
            node = node[segment]
        key = operation.path[-1]
        if isinstance(operation, RemoveOperation):
            if key not in node:
                raise ValueError("remove path does not exist")
            del node[key]
        elif isinstance(operation, ReplaceValueOperation):
            if key not in node:
                raise ValueError("replace path must be an existing field")
            node[key] = deepcopy(operation.value)
        elif isinstance(operation, ReplaceOperation):
            if key not in node or type(node[key]) is not dict:
                raise ValueError("replace path must be an existing object")
            node[key] = deepcopy(operation.value)
        else:
            node[key] = merge(node.get(key), operation.value)
    return result
