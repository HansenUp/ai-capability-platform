"""Explicit tool intent over current scoped catalogs. Pure, no authority or I/O.

This module does not discover, save, execute, cache ACLs or change quality gates.
Parent adapters must supply catalog responses from the actual signed-human/target
read, with owner/baseline checks before and after their awaits.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from ai_contract import ToolSpec
from runtime.execution import builder_patch
from runtime.quality import tool_evidence

PROTOCOL = "builder-typed-tool-intent-v1"
OBSERVATION_PROTOCOL = "builder-current-local-readonly-tools-v1"
PROFILE_ID = tool_evidence.POLICY
MAX_TOOLS = 2
MAX_CATALOG_ITEMS = 5
SHA = r"^[a-f0-9]{64}$"
REF = r"^[a-f0-9]{16}$"


class ToolClarification(ValueError):
    """Fixed pure compatibility reason, never an authorization success."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class ToolAuthorityChanged(ValueError):
    code = "BUILDER_TOOLS_SOURCE_CHANGED"

    def __init__(self):
        super().__init__(self.code)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Keep(Strict):
    mode: Literal["keep"]


class NoneSelected(Strict):
    mode: Literal["none"]


class Inherit(Strict):
    mode: Literal["inherit"]


class Requested(Strict):
    mode: Literal["selected"]
    names: list[str] = Field(min_length=1, max_length=MAX_TOOLS)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.names)) != len(self.names) or any(not v.strip() or len(v) > 128 for v in self.names):
            raise ValueError("Invalid declared tool names")
        return self


class Selected(Strict):
    mode: Literal["selected"]
    profile_ref: str = Field(pattern=REF)
    references: list[Annotated[str, Field(pattern=REF)]] = Field(min_length=1, max_length=MAX_TOOLS)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.references)) != len(self.references):
            raise ValueError("Duplicate selected tool reference")
        return self


Request = Annotated[Keep | NoneSelected | Inherit | Requested, Field(discriminator="mode")]
Selection = Annotated[Keep | NoneSelected | Inherit | Selected, Field(discriminator="mode")]
REQUEST = TypeAdapter(Request)
SELECTION = TypeAdapter(Selection)


class Scope(Strict):
    tenant_id: str = Field(min_length=1, max_length=64)
    subject: str = Field(min_length=7, max_length=128, pattern=r"^human:.+$")
    session_id: str = Field(pattern=r"^[a-f0-9]{32,64}$")
    agent_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    session_revision: int = Field(ge=0)
    baseline_digest: str = Field(pattern=SHA)


def canonical(value):
    builder_patch.safe_json(value)
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(text.encode()) > 65536:
        raise ValueError("Tool contract exceeds byte budget")
    return text


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def contract_digest():
    return digest(
        {
            "protocol": PROTOCOL,
            "request": REQUEST.json_schema(),
            "selection": SELECTION.json_schema(),
            "rules": tool_evidence.RULES,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
    )


def observe_tools(scope, tools, *, quality_profile_available, gateway_catalog_digest=None):
    """Adapt an already-authorized current ToolSpec list; not a discovery API.

    The caller must intersect actual Gateway results with these current local
    descriptors before invoking this function. These hashes are integrity pins,
    never a substitute for that authenticated lookup or a save-time recheck.
    """
    scope = Scope.model_validate(scope).model_dump()
    if gateway_catalog_digest is not None and (
        type(gateway_catalog_digest) is not str
        or len(gateway_catalog_digest) != 64
        or any(c not in "0123456789abcdef" for c in gateway_catalog_digest)
    ):
        raise ValueError("Actual Gateway catalog digest required")
    if type(quality_profile_available) is not bool or type(tools) is not list or len(tools) > MAX_CATALOG_ITEMS:
        raise ValueError("Invalid current tools observation")
    from fastapi import HTTPException

    items = []
    for spec in tools:
        if not isinstance(spec, ToolSpec):
            raise ValueError("Actual ToolSpec required")
        try:
            tool_evidence._safe_spec(spec)
        except HTTPException as exc:
            raise ToolClarification("BUILDER_TOOLS_READONLY_PROFILE_REQUIRED") from exc
        spec_value = spec.model_dump(mode="json")
        items.append({"name": spec.name, "spec": spec_value, "spec_digest": digest(spec_value)})
    if len({i["name"] for i in items}) != len(items):
        raise ToolAuthorityChanged()
    # Revision remains in the observation; references bind owner/target/baseline.
    stable_scope = {k: v for k, v in scope.items() if k != "session_revision"}
    for item in items:
        item["reference"] = digest({"scope": stable_scope, "spec": item["spec"]})[:16]
    if len({i["reference"] for i in items}) != len(items):
        raise ToolAuthorityChanged()
    value = {
        "protocol": OBSERVATION_PROTOCOL,
        "gateway_catalog_digest": gateway_catalog_digest,
        "normalization_origin": "current-signed-gateway-local-readonly-intersection-v1"
        if gateway_catalog_digest
        else "pure-spec-projection-not-authorization",
        "scope": scope,
        "items": items,
        "quality_profile_available": quality_profile_available,
        "profile_ref": digest({"scope": stable_scope, "items": items, "rules": tool_evidence.RULES})[:16],
        "selection_is_authorization": False,
    }
    value["observation_digest"] = digest(value)
    return value


def validate_observation(value, *, expected_scope):
    if type(value) is not dict or set(value) != {
        "protocol",
        "scope",
        "items",
        "quality_profile_available",
        "profile_ref",
        "selection_is_authorization",
        "observation_digest",
        "gateway_catalog_digest",
        "normalization_origin",
    }:
        raise ToolAuthorityChanged()
    if value["protocol"] != OBSERVATION_PROTOCOL or value["selection_is_authorization"] is not False:
        raise ToolAuthorityChanged()
    if value["scope"] != Scope.model_validate(expected_scope).model_dump():
        raise ToolAuthorityChanged()
    try:
        specs = [ToolSpec.model_validate(i["spec"]) for i in value["items"]]
        actual = observe_tools(
            expected_scope,
            specs,
            quality_profile_available=value["quality_profile_available"],
            gateway_catalog_digest=value["gateway_catalog_digest"],
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise ToolAuthorityChanged() from exc
    if canonical(actual) != canonical(value):
        raise ToolAuthorityChanged()
    return actual


def selection_schema(request, *, observation=None, expected_scope=None):
    req = REQUEST.validate_python(request)
    if req.mode != "selected":
        return type(req).model_json_schema()
    if observation is None or expected_scope is None:
        raise ToolClarification("BUILDER_TOOLS_DISCOVERY_REQUIRED")
    obs = validate_observation(observation, expected_scope=expected_scope)
    if not obs["quality_profile_available"]:
        raise ToolClarification("BUILDER_TOOLS_QUALITY_PROFILE_UNAVAILABLE")
    indexed = {i["name"]: i for i in obs["items"]}
    if any(name not in indexed for name in req.names):
        raise ToolClarification("BUILDER_TOOLS_NO_AUTHORIZED_MATCH")
    schema = Selected.model_json_schema()
    schema["properties"]["profile_ref"] = {"const": obs["profile_ref"]}
    schema["properties"]["references"] = {"const": [indexed[name]["reference"] for name in req.names]}
    return schema


def resolve_selection(request, selection, *, observation=None, expected_scope=None):
    from jsonschema import Draft202012Validator

    req = REQUEST.validate_python(request)
    selected = SELECTION.validate_python(selection)
    if req.mode != selected.mode:
        raise ValueError("Tool mode must match the original declaration")
    Draft202012Validator(selection_schema(request, observation=observation, expected_scope=expected_scope)).validate(selected.model_dump())
    if req.mode != "selected":
        return {"mode": req.mode}
    return {
        "mode": "selected",
        "names": req.names,
        "profile_ref": selected.profile_ref,
        "references": selected.references,
        "observation_digest": observation["observation_digest"],
    }


def apply_configuration(config, request, selection, *, observation=None, expected_scope=None, execution_kind="chat", harness=None):
    """Apply an explicit operation before proposal creation, never repair output."""
    resolved = resolve_selection(request, selection, observation=observation, expected_scope=expected_scope)
    canonical(config)
    if type(config) is not dict:
        raise ValueError("Configuration object required")
    result = deepcopy(config)
    mode = resolved["mode"]
    if mode == "keep":
        return result
    if mode in {"none", "inherit"}:
        if "quality_tools" in result:
            raise ToolClarification("BUILDER_TOOLS_EXISTING_QUALITY_PROFILE_CONFLICT")
        if mode == "none":
            result["tools"] = []
        else:
            if execution_kind not in {"chat", "keep"} or "local_generation" in result or "synthetic_rag" in result:
                raise ToolClarification("BUILDER_TOOLS_EXECUTION_INCOMPATIBLE")
            result.pop("tools", None)
        return result
    incompatible = {
        "local_generation",
        "synthetic_rag",
        "skills",
        "hooks",
        "discovery",
        "summaries",
        "user_input",
        "parallel_tool_calls",
        "resource_mounts",
        "knowledge",
        "retrieval",
        "rag",
        "pipeline",
        "quality_governed",
    }
    if (
        execution_kind not in {"chat", "keep"}
        or harness not in {None, "mock"}
        or any(k in result for k in incompatible)
        or result.get("data_class", "public") != "public"
    ):
        raise ToolClarification("BUILDER_TOOLS_EXECUTION_INCOMPATIBLE")
    if "quality_tools" in result and result["quality_tools"] != {"policy": PROFILE_ID}:
        raise ToolClarification("BUILDER_TOOLS_EXISTING_QUALITY_PROFILE_CONFLICT")
    result["tools"] = resolved["names"]
    result["quality_tools"] = {"policy": PROFILE_ID}
    return result


def recheck_selection(request, selection, *, planned_observation, current_observation, planned_scope, current_scope):
    before = Scope.model_validate(planned_scope).model_dump()
    after = Scope.model_validate(current_scope).model_dump()
    if {k: v for k, v in before.items() if k != "session_revision"} != {k: v for k, v in after.items() if k != "session_revision"}:
        raise ToolAuthorityChanged()
    try:
        old = resolve_selection(request, selection, observation=planned_observation, expected_scope=before)
        new = resolve_selection(request, selection, observation=current_observation, expected_scope=after)
    except (ValueError, KeyError, TypeError) as exc:
        raise ToolAuthorityChanged() from exc
    # Snapshot revisions differ legitimately, but selected specification pins must not.
    old.pop("observation_digest", None)
    new.pop("observation_digest", None)
    if old != new:
        raise ToolAuthorityChanged()
    return new


def observe_gateway_catalog(envelope, *, expected_scope, local_specs, quality_profile_available, requested_names=None):
    """Intersect actual scoped Gateway catalog with current local descriptors.

    Call only after authenticated discovery and its late identity/source check.
    HTTP permission/source failures must propagate without calling this function.
    """
    scope = Scope.model_validate(expected_scope).model_dump()
    if type(envelope) is not dict:
        raise ToolAuthorityChanged()
    expected = {
        "protocol": "builder-session-capabilities-v1",
        "session_id": scope["session_id"],
        "tenant_id": scope["tenant_id"],
        "user_id": scope["subject"].removeprefix("human:"),
        "agent_id": scope["agent_id"],
        "version": scope["version"],
        "category": "tools",
    }
    if any(envelope.get(k) != v for k, v in expected.items()) or envelope.get("selection_is_authorization") is not False:
        raise ToolAuthorityChanged()
    if envelope.get("status") != "verified_current_catalog":
        raise ToolClarification("BUILDER_TOOLS_DISCOVERY_UNAVAILABLE")
    catalog = envelope.get("catalog")
    if type(catalog) is not dict:
        raise ToolAuthorityChanged()
    pins = {
        "tenant_id": scope["tenant_id"],
        "subject": scope["subject"],
        "agent_id": scope["agent_id"],
        "version": scope["version"],
        "source": "gateway_policy_search",
        "config_digest": scope["baseline_digest"],
    }
    if any(catalog.get(k) != v for k, v in pins.items()):
        raise ToolAuthorityChanged()
    if catalog.get("degraded") is not False or catalog.get("complete") is not False or catalog.get("snapshot_guaranteed") is not False:
        raise ToolClarification("BUILDER_TOOLS_DISCOVERY_UNAVAILABLE")
    entries = catalog.get("tools")
    if type(entries) is not list or len(entries) > MAX_CATALOG_ITEMS:
        raise ToolAuthorityChanged()
    wanted = None if requested_names is None else set(Requested(mode="selected", names=requested_names).names)
    specs = {spec.name: spec for spec in local_specs}
    selected, names = [], set()
    for item in entries:
        if type(item) is not dict or type(item.get("name")) is not str or item["name"] in names:
            raise ToolAuthorityChanged()
        names.add(item["name"])
        if item.get("tenant") != scope["tenant_id"]:
            raise ToolAuthorityChanged()
        if wanted is not None and item["name"] not in wanted:
            continue
        spec = specs.get(item["name"])
        if spec is None or item.get("tenant") != scope["tenant_id"] or item.get("decision") != "allow":
            raise ToolClarification("BUILDER_TOOLS_NO_AUTHORIZED_MATCH")
        for key, actual in {
            "id": spec.capability_id,
            "input_schema": spec.input_schema,
            "risk_level": "read",
            "data_class": "public",
            "supports_dry_run": spec.supports_dry_run,
            "requires_idempotency_key": False,
        }.items():
            if type(item.get(key)) is not type(actual) or canonical(item[key]) != canonical(actual):
                raise ToolAuthorityChanged()
        # LOCAL_TOOLS is an execution/schema bound, not the current Gateway
        # classification. The established assembler prefers authenticated
        # Gateway metadata over its legacy internal fallback. Only this exact
        # public allowed catalog may supply the resolved classification here.
        if spec.name not in tool_evidence.ALLOWED or spec.data_class not in {"public", "internal"}:
            raise ToolAuthorityChanged()
        selected.append(spec.model_copy(update={"data_class": item["data_class"]}))
    if wanted is not None and {spec.name for spec in selected} != wanted:
        raise ToolClarification("BUILDER_TOOLS_NO_AUTHORIZED_MATCH")
    return observe_tools(scope, selected, quality_profile_available=quality_profile_available, gateway_catalog_digest=digest(envelope))
