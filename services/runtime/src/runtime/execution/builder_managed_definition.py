"""Canonical protected Runtime AgentVersion definition, never a user template."""

from __future__ import annotations

import hashlib
import json
import re

from ai_contract import ToolSpec
from runtime.execution import builder_managed_loop as contract
from runtime.execution import builder_managed_profiles as profiles
from runtime.execution import builder_tool_decision_v9 as decision

AGENT_ID_PREFIX = "platform-builder-"
VERSION = "managed-builder-v1"
HARNESS = "managed-builder"
MODEL_ALIAS = "managed-builder-planner"
SYSTEM = decision.SYSTEM


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def derive_id(tenant: str) -> str:
    if type(tenant) is not str or not 1 <= len(tenant) <= 64:
        raise ValueError("Managed Builder tenant invalid")
    return AGENT_ID_PREFIX + hashlib.sha256(tenant.encode()).hexdigest()[:32]


def runtime_session_id(session_id: str) -> str:
    if type(session_id) is not str or not session_id:
        raise ValueError("Managed Builder session invalid")
    return "builder-" + hashlib.sha256(session_id.encode()).hexdigest()[:32]


def current_version() -> str:
    return profiles.current().version


def resource_pins(version: str) -> dict:
    """Expected resource identity only; actual assets are verified at execution."""
    resource = profiles.by_version(version).decision.builder_model14
    contract_digest = getattr(resource, "resource_contract_digest", None)
    if contract_digest is None and version not in {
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
        return {}
    if not callable(contract_digest):
        raise ValueError("Managed Builder resource contract identity missing")
    pins = {
        "planner_manifest_digest": resource.manifest()["manifest_digest"],
        "planner_resource_contract_digest": contract_digest(),
    }
    if any(type(value) is not str or re.fullmatch("[a-f0-9]{64}", value) is None for value in pins.values()):
        raise ValueError("Managed Builder resource contract identity invalid")
    return pins


def native_protocol_pins(version: str) -> dict:
    if version not in {"managed-builder-v14", "managed-builder-v15", "managed-builder-v16", "managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
        return {}
    pins = profiles.by_version(version).decision.native_protocol_pins()
    if (
        type(pins) is not dict
        or set(pins) != {"native_protocol", "native_template_sha256", "native_data_encoding", "native_compiler_digest"}
        or type(pins["native_protocol"]) is not str
        or type(pins["native_data_encoding"]) is not str
        or any(
            type(pins[key]) is not str or re.fullmatch(r"[a-f0-9]{64}", pins[key]) is None
            for key in ("native_template_sha256", "native_compiler_digest")
        )
    ):
        raise ValueError("Managed Builder native protocol contract invalid")
    return pins


def canonical_fields(tenant: str, version: str | None = None) -> dict:
    profile = profiles.by_version(version) if version is not None else profiles.current()
    decision = profile.decision
    definitions = tool_definitions(profile.version)
    fields = {
        "agent_id": derive_id(tenant),
        "tenant_id": tenant,
        "version": profile.version,
        "harness": HARNESS,
        "model_alias": MODEL_ALIAS,
        "system_prompt": decision.SYSTEM,
        "config": {
            "managed_builder": {
                "protocol": contract.PROTOCOL,
                "version": profile.version,
                "tool_schema_digest": hashlib.sha256(canonical(definitions)).hexdigest(),
                "planner_manifest_digest": decision.builder_model14.manifest()["manifest_digest"],
                "decision_policy": profile.policy,
                "decision_system_digest": hashlib.sha256(decision.SYSTEM.encode()).hexdigest(),
                "decision_projection_version": decision.PROJECTION_VERSION,
            },
            "data_class": "public",
            "tools": [item["name"] for item in definitions],
            "budget": {
                "max_total_tokens": contract.MAX_TOTAL_TOKENS,
                "max_wall_s": contract.wall_seconds(),
                "max_rounds": contract.MAX_STEPS,
            },
        },
    }
    fields["config"]["managed_builder"].update(resource_pins(profile.version), **native_protocol_pins(profile.version))
    guide_version = getattr(decision, "TOOL_CATALOG_VERSION", None)
    if guide_version is not None:
        guide_digest = getattr(decision, "tool_catalog_digest", None)
        if not isinstance(guide_version, str) or not 1 <= len(guide_version) <= 128 or not callable(guide_digest):
            raise ValueError("Managed Builder tool guide identity invalid")
        value = guide_digest()
        if not isinstance(value, str) or re.fullmatch("[a-f0-9]{64}", value) is None:
            raise ValueError("Managed Builder tool guide digest invalid")
        fields["config"]["managed_builder"].update(tool_catalog_version=guide_version, tool_catalog_digest=value)
    if profile.version in {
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
        fields["config"]["managed_builder"]["max_native_calls"] = profiles.native_call_limit(profile.version)
        choice_version = getattr(decision, "CHOICE_CONTRACT_VERSION", None)
        choice_digest = getattr(decision, "choice_contract_digest", None)
        if not isinstance(choice_version, str) or not 1 <= len(choice_version) <= 128 or not callable(choice_digest):
            raise ValueError("Managed Builder execution choice contract invalid")
        value = choice_digest()
        if not isinstance(value, str) or re.fullmatch("[a-f0-9]{64}", value) is None:
            raise ValueError("Managed Builder execution choice contract digest invalid")
        fields["config"]["managed_builder"].update(execution_choice_version=choice_version, execution_choice_contract_digest=value)
    return fields


def definition_digest(tenant: str, version: str | None = None) -> str:
    return hashlib.sha256(canonical(canonical_fields(tenant, version))).hexdigest()


def reserved(agent_id: str) -> bool:
    return type(agent_id) is str and agent_id.startswith(AGENT_ID_PREFIX)


def initial_messages(
    tenant: str, session_id: str, turn_id: str, operator_role: str, plan_input: dict, version: str | None = None, *, source_bundle: dict | None = None
) -> list[dict]:
    """The private admission endpoint must authorize these server-owned fields."""
    from runtime.execution.builder_planner import PlanInput

    body = PlanInput.model_validate(plan_input).model_dump(mode="json")
    binding = {
        "protocol": "managed-builder-input-v1",
        "session_id": session_id,
        "turn_id": turn_id,
        "definition_digest": definition_digest(tenant, version),
        "operator_role": operator_role,
        "plan_input": body,
    }
    actual = version or current_version()
    if actual in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
        if type(source_bundle) is not dict:
            raise ValueError("V22 requires original owned source bundle")
        binding["source_bundle"] = source_bundle
    elif source_bundle is not None:
        raise ValueError("Legacy profiles cannot carry new source bundles")
    return [{"role": "user", "content": canonical(binding).decode()}]


def matches(agent) -> bool:
    """A marker alone is insufficient; every controlled field must match."""
    if getattr(agent, "harness", None) == "semantic-builder":
        from runtime.execution import builder_semantic_managed_v1
        return builder_semantic_managed_v1.matches(agent)
    if not reserved(getattr(agent, "agent_id", "")) or getattr(agent, "harness", None) != HARNESS:
        return False
    try:
        expected = canonical_fields(agent.tenant_id, agent.version)
    except ValueError:
        return False
    return all(getattr(agent, key, None) == expected[key] for key in expected)


def tool_definitions(version: str = VERSION) -> list[dict]:
    profile = profiles.by_version(version)
    if version not in {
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
        return contract.tool_definitions()
    definitions = profile.decision.raw_tool_definitions()
    expected_names = ({"read_current_draft", "record_requirements", "discover_tools", "discover_models", "discover_rag", "propose_selection"} if version in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"} else (
        {"read_current_draft", "record_requirements", "discover_models", "discover_rag", "propose_selection"}
        if version in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"}
        else {item["name"] for item in contract.tool_definitions()}
    ))
    if (
        type(definitions) is not list
        or len(definitions) != len(expected_names)
        or any(type(item) is not dict or set(item) != {"name", "description", "input_schema"} for item in definitions)
        or {item["name"] for item in definitions} != expected_names
    ):
        raise ValueError("Managed Builder versioned tools differ from fixed allowlist")
    return definitions


def tool_specs(version: str = VERSION) -> list[ToolSpec]:
    return [ToolSpec(**item, data_class="public") for item in tool_definitions(version)]


def assemble(agent):
    from runtime.assemble.assembler import Assembled

    if not matches(agent):
        raise ValueError("Managed Builder definition mismatch")
    if agent.harness == "semantic-builder":
        from runtime.execution import builder_semantic_managed_v1
        return builder_semantic_managed_v1.assemble(agent)
    specs = tool_specs(agent.version)
    return Assembled(
        system_prompt=agent.system_prompt,
        tools=specs,
        skills=[],
        core_tool_limit=len(specs),
        report={
            "managed_builder": {"definition_digest": definition_digest(agent.tenant_id, agent.version), "version": agent.version},
            "tools": [tool.name for tool in specs],
            "skills": [],
        },
        system_parts=[("system", agent.system_prompt)],
    )
