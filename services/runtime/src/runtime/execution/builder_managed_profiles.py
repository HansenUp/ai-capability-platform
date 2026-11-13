"""Explicit versioned managed-Builder profiles; historical identity is immutable."""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Profile:
    version: str
    policy: str
    module_name: str

    @property
    def decision(self):
        module = importlib.import_module(self.module_name)
        if module.POLICY != self.policy:
            raise ValueError("Managed Builder profile module identity differs")
        return module


PROFILES = MappingProxyType(
    {
        "managed-builder-v1": Profile(
            "managed-builder-v1", "builder-managed-tool-decision-v9", "runtime.execution.builder_tool_decision_v9"
        ),
        "managed-builder-v2": Profile(
            "managed-builder-v2", "builder-managed-tool-decision-v10", "runtime.execution.builder_tool_decision_v10"
        ),
        "managed-builder-v3": Profile(
            "managed-builder-v3", "builder-managed-tool-decision-v11", "runtime.execution.builder_tool_decision_v11"
        ),
        "managed-builder-v4": Profile(
            "managed-builder-v4", "builder-managed-tool-decision-v12", "runtime.execution.builder_tool_decision_v12"
        ),
        "managed-builder-v5": Profile(
            "managed-builder-v5", "builder-managed-tool-decision-v13", "runtime.execution.builder_tool_decision_v13"
        ),
        "managed-builder-v6": Profile(
            "managed-builder-v6", "builder-managed-tool-decision-v14", "runtime.execution.builder_tool_decision_v14"
        ),
        "managed-builder-v7": Profile(
            "managed-builder-v7", "builder-managed-tool-decision-v15", "runtime.execution.builder_tool_decision_v15"
        ),
        "managed-builder-v8": Profile(
            "managed-builder-v8", "builder-managed-tool-decision-v16", "runtime.execution.builder_tool_decision_v16"
        ),
        "managed-builder-v10": Profile(
            "managed-builder-v10", "builder-managed-tool-decision-v18", "runtime.execution.builder_tool_decision_v18"
        ),
        "managed-builder-v11": Profile(
            "managed-builder-v11", "builder-managed-tool-decision-v19", "runtime.execution.builder_tool_decision_v19"
        ),
        "managed-builder-v12": Profile(
            "managed-builder-v12", "builder-managed-tool-decision-v20", "runtime.execution.builder_tool_decision_v20"
        ),
        "managed-builder-v13": Profile(
            "managed-builder-v13", "builder-managed-tool-decision-v21", "runtime.execution.builder_tool_decision_v21"
        ),
        "managed-builder-v14": Profile(
            "managed-builder-v14", "builder-managed-tool-decision-v22", "runtime.execution.builder_tool_decision_v22"
        ),
        "managed-builder-v15": Profile(
            "managed-builder-v15", "builder-managed-tool-decision-v23", "runtime.execution.builder_tool_decision_v23"
        ),
        "managed-builder-v16": Profile(
            "managed-builder-v16", "builder-managed-tool-decision-v24", "runtime.execution.builder_tool_decision_v24"
        ),
        "managed-builder-v17": Profile(
            "managed-builder-v17", "builder-managed-staged-decision-v1", "runtime.execution.builder_staged_tool_policy_v1"
        ),
        "managed-builder-v18": Profile(
            "managed-builder-v18", "builder-managed-staged-decision-v2", "runtime.execution.builder_staged_tool_policy_v2"
        ),
        "managed-builder-v19": Profile(
            "managed-builder-v19", "builder-managed-staged-decision-v3", "runtime.execution.builder_staged_tool_policy_v3"
        ),
        "managed-builder-v20": Profile(
            "managed-builder-v20", "builder-managed-staged-decision-v4", "runtime.execution.builder_staged_tool_policy_v4"
        ),
        # V5 changes planning stages/prompt; the locked compiler and requirements wire remain v4.
        "managed-builder-v21": Profile(
            "managed-builder-v21", "builder-managed-staged-decision-v5", "runtime.execution.builder_staged_tool_policy_v5"
        ),
        # Explicit v6; endpoints remain disabled until source-bound admission is integrated.
        "managed-builder-v22": Profile(
            "managed-builder-v22", "builder-managed-staged-decision-v6", "runtime.execution.builder_staged_tool_policy_v6"
        ),
        "managed-builder-v24": Profile(
            "managed-builder-v24", "builder-managed-staged-decision-v8", "runtime.execution.builder_staged_tool_policy_v8"
        ),
        "managed-builder-v25": Profile(
            "managed-builder-v25", "builder-managed-staged-decision-v9", "runtime.execution.builder_staged_tool_policy_v9"
        ),
        "managed-builder-v9": Profile(
            "managed-builder-v9", "builder-managed-tool-decision-v17", "runtime.execution.builder_tool_decision_v17"
        ),
    }
)


def by_version(version: str) -> Profile:
    if type(version) is not str or version not in PROFILES:
        raise ValueError("Managed Builder version unsupported")
    return PROFILES[version]


def current() -> Profile:
    selected = os.getenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY")
    matches = [profile for profile in PROFILES.values() if profile.policy == selected]
    if len(matches) != 1:
        raise ValueError("Explicit managed Builder profile selection required")
    return matches[0]


def for_execution(version: str) -> Profile:
    actual = by_version(version)
    if current() != actual:
        raise ValueError("Historical Builder runs cannot execute under a different selected profile")
    return actual


def native_call_limit(version: str) -> int:
    actual = by_version(version)
    if actual.version not in {
        "managed-builder-v6",
        "managed-builder-v7",
        "managed-builder-v8",
        "managed-builder-v9",
        "managed-builder-v10",
        "managed-builder-v11",
        "managed-builder-v12",
        "managed-builder-v13",
        "managed-builder-v14",
        "managed-builder-v15",
        "managed-builder-v16",
        "managed-builder-v17",
        "managed-builder-v18",
        "managed-builder-v19",
        "managed-builder-v20",
        "managed-builder-v21",
        "managed-builder-v22",
        "managed-builder-v24",
        "managed-builder-v25",
    }:
        return 6
    limit = getattr(actual.decision, "MAX_NATIVE_CALLS", None)
    if type(limit) is not int or limit != 8:
        raise ValueError("Managed Builder native call limit differs from its version")
    return limit
