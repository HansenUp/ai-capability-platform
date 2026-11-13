"""Immutable model release contract; mutable gateway aliases are never version evidence.

The configured gateway must enforce atomic-model-version-v1 at the completion
boundary. Stock LiteLLM model/info does not advertise this protocol and therefore
cannot authorize a new real-model release. No historical snapshot is rewritten.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from runtime.config import Settings, settings
from runtime.state.db import AgentVersion

if TYPE_CHECKING:
    from runtime.llm.client import LLMClient


MODEL_HARNESSES = frozenset({"litellm", "claude-sdk", "goose", "dsh"})
PROTOCOL = "atomic-model-version-v1"


class ModelVersionError(ValueError):
    """Publication/execution must fail before a model call, without leaking upstream content."""

    code = "MODEL_VERSION_UNVERIFIED"


class ModelPin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal[1] = 1
    alias: str = Field(min_length=1, max_length=64)
    provider_model: str = Field(min_length=1, max_length=256)
    provider_version: str = Field(min_length=1, max_length=128)
    deployment_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    route_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("provider_version", "provider_model")
    @classmethod
    def concrete_provider_version(cls, value: str) -> str:
        if re.search(r"(?:^|[-_:/\.])(latest|stable|default|current|rolling|main|master|production)(?:$|[-_:/\.])", value, re.I):
            raise ValueError("mutable provider version labels are not immutable evidence")
        return value


@dataclass(frozen=True)
class ExecutionPlan:
    status: Literal["locked", "not_applicable", "legacy_unverified", "managed_local_locked", "managed_remote_synthetic"]
    pins: dict[str, ModelPin]
    local_evidence: dict[str, Any] | None = None


_ACTIVE: ContextVar[ExecutionPlan | None] = ContextVar("runtime_model_version_plan", default=None)


def pins_of(agent: AgentVersion) -> dict[str, ModelPin]:
    raw = (agent.config or {}).get("model_versions")
    if raw is None:
        return {}
    try:
        if not isinstance(raw, dict) or len(raw) > 16:
            raise ValueError
        out = {alias: ModelPin.model_validate(value) for alias, value in raw.items()}
        if any(not isinstance(alias, str) or pin.alias != alias for alias, pin in out.items()):
            raise ValueError
        return out
    except (ValidationError, ValueError, TypeError) as exc:
        raise ModelVersionError("model_versions must contain valid alias-bound immutable pins") from exc


async def current_pin(alias: str, *, client: LLMClient | None = None) -> ModelPin:
    from runtime import llm

    try:
        # Fresh, uncached lookup is distinct from best-effort usage alias resolution.
        raw = await (client or llm.get_client()).version_manifest(alias)
        pin = ModelPin.model_validate(raw)
        if pin.alias != alias:
            raise ValueError
        return pin
    except Exception as exc:
        raise ModelVersionError("model gateway cannot verify an atomic immutable model deployment") from exc


def _model_path(agent: AgentVersion, conf: Settings) -> str:
    """Only a trusted, explicitly model-free Mock adapter can be exempted.

    User-controlled harness strings outside a list cannot prove absence of models.
    Registered Mock subclasses are local synthetic fixtures, never native engines.
    """
    harness = agent.harness or conf.harness
    from runtime.harness import registry
    from runtime.harness.litellm import LiteLLMHarness
    from runtime.harness.mock import MockHarness

    try:
        adapter = registry.get(harness)
    except (KeyError, ValueError, RuntimeError, ImportError):
        return "unsupported"
    if isinstance(adapter, LiteLLMHarness):
        return "pinned"
    return "model_free" if isinstance(adapter, MockHarness) else "unsupported"


async def validate_publish(agent: AgentVersion, summary_aliases: list[str] | None = None) -> ExecutionPlan:
    path = _model_path(agent, settings)
    if path == "unsupported":
        raise ModelVersionError("this harness has no verified atomic model-pin request path; release blocked")
    required = list(dict.fromkeys(([agent.model_alias] if path == "pinned" else []) + (summary_aliases or [])))
    if not required:
        # A malformed explicit lock is not accepted just because this is a Mock release.
        pins_of(agent)
        return ExecutionPlan("not_applicable", {})
    pins = pins_of(agent)
    for alias in required:
        pin = pins.get(alias)
        if pin is None:
            raise ModelVersionError("every real model and summary model requires an explicit model_versions pin")
        if pin != await current_pin(alias):
            raise ModelVersionError("frozen model version differs from the current immutable gateway deployment")
    return ExecutionPlan("locked", pins)


async def verify_execution(agent: AgentVersion, *, cfg: Settings | None = None) -> ExecutionPlan:
    conf = cfg or settings
    from runtime.execution import builder_managed_definition as managed

    if agent.harness == "semantic-builder":
        from runtime.api import auth
        from runtime.execution import builder_semantic_managed_v1 as semantic_managed

        if (
            not semantic_managed.matches(agent)
            or conf.runtime_env != "dev"
            or not auth.settings.auth_required
            or os.getenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION") != "1"
        ):
            raise ModelVersionError("Explicit synthetic semantic Builder definition unavailable")
        return ExecutionPlan(
            "managed_remote_synthetic",
            {},
            {
                "managed_agent_version": agent.version,
                "phase": agent.config["managed_builder"]["phase"],
                "semantic_contract_digest": agent.config["managed_builder"]["contract_digest"],
                "provider_declaration": agent.config["managed_builder"].get("provider"),
                "identity_kind": "mutable_remote_declaration"
                if agent.version
                in {
                    semantic_managed.PLANNING,
                    semantic_managed.V6_PLANNING,
                    semantic_managed.V7_PLANNING,
                    semantic_managed.V8_PLANNING,
                    semantic_managed.V9_PLANNING,
                }
                else "no_model_readonly",
                "model_called": False,
                "model_call_applicable": agent.version
                in {
                    semantic_managed.PLANNING,
                    semantic_managed.V6_PLANNING,
                    semantic_managed.V7_PLANNING,
                    semantic_managed.V8_PLANNING,
                    semantic_managed.V9_PLANNING,
                },
                "provider_gateway_pin": False,
                "production_release_eligible": False,
                "qualification": "NOT_QUALIFIED",
            },
        )
    if managed.reserved(agent.agent_id) or agent.harness == managed.HARNESS or "managed_builder" in (agent.config or {}):
        from runtime.execution import builder_managed_profiles as profiles
        from runtime.execution import builder_run_failure_diagnostics as diagnostics

        try:
            try:
                selected = profiles.for_execution(agent.version)
            except ValueError as exc:
                raise ModelVersionError("Explicit managed Builder profile differs from actual AgentVersion") from exc
            if not managed.matches(agent) or conf.runtime_env != "dev" or os.getenv("RUNTIME_BUILDER_MODEL") != "qwen2.5-14b":
                raise ModelVersionError("Managed Builder requires its canonical definition and explicit locked local policy")
            planner_resource = selected.decision.builder_model14

            try:
                manifest = await asyncio.to_thread(planner_resource.verify)
            except (ValueError, OSError, TypeError) as exc:
                raise ModelVersionError("Managed Builder locked local model unavailable") from exc
            return ExecutionPlan(
                "managed_local_locked",
                {},
                {
                    "model_selection": planner_resource.MODEL,
                    "model_id": manifest["model_id"],
                    "revision": manifest["revision"],
                    "model_manifest_digest": manifest["manifest_digest"],
                    "definition_digest": managed.definition_digest(agent.tenant_id, agent.version),
                    "planning_policy": selected.policy,
                    "managed_agent_version": selected.version,
                    "qualification": "NOT_QUALIFIED",
                    "provider_gateway_pin": False,
                    **managed.resource_pins(agent.version),
                    **managed.native_protocol_pins(agent.version),
                },
            )
        except (ValueError, OSError, TypeError) as exc:
            diagnostics.capture_current(exc, stage="execution_model_verify")
            raise
    path = _model_path(agent, conf)
    pins = pins_of(agent)
    if path == "model_free" and not pins:
        return ExecutionPlan("not_applicable", {})
    if not pins:
        if conf.runtime_env == "dev" and os.environ.get("RUNTIME_ALLOW_LEGACY_MODEL_VERSION") == "1":
            return ExecutionPlan("legacy_unverified", {})
        raise ModelVersionError("legacy published model version is unverified; create and publish a new pinned version")
    if path == "unsupported":
        raise ModelVersionError("this harness cannot enforce the frozen model version at request time")
    if path == "pinned" and agent.model_alias not in pins:
        raise ModelVersionError("active model alias is absent from the immutable model lock")
    for alias, pin in pins.items():
        if pin != await current_pin(alias):
            raise ModelVersionError("model gateway deployment drift detected; execution blocked")
    return ExecutionPlan("locked", pins)


@contextmanager
def execution_scope(plan: ExecutionPlan) -> Iterator[None]:
    token = _ACTIVE.set(plan)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


async def pinned_request(alias: str, body: dict[str, Any], *, client: LLMClient | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """Every completion, including summaries, must use its own frozen deployment.

    The gateway atomically captures the immutable deployment identified by model
    and rejects a mismatching X-Model-Version-Pin. Alias changes between GET and
    POST cannot select a different deployment. No raw credentials are retained.
    """
    plan = _ACTIVE.get()
    if plan is None or plan.status == "legacy_unverified":
        return body, {}
    if plan.status == "not_applicable":
        raise ModelVersionError("a model-free Run cannot make an unpinned model or summary request")
    pin = plan.pins.get(alias)
    if pin is None:
        raise ModelVersionError("model call is not part of the published immutable model lock")
    observed = await current_pin(alias, client=client) if client is not None else await current_pin(alias)
    if pin != observed:
        raise ModelVersionError("model gateway changed before completion; request blocked")
    allowed = {
        "model",
        "messages",
        "tools",
        "max_tokens",
        "temperature",
        "stream",
        "stream_options",
        "disable_fallbacks",
        "fallbacks",
        "context_window_fallbacks",
        "metadata",
        "parallel_tool_calls",
        "tool_choice",
        "response_format",
        "top_p",
        "seed",
        "presence_penalty",
        "frequency_penalty",
        "stop",
        "thinking",
        "reasoning_effort",
    }
    if set(body) - allowed:
        raise ModelVersionError("pinned model request cannot override routing or add unverified gateway options")
    request = dict(body)
    request.update(model=pin.deployment_id, disable_fallbacks=True, fallbacks=[], context_window_fallbacks=[])
    return request, {"X-Model-Version-Pin": pin.route_sha256, "X-Model-Version-Protocol": PROTOCOL}


def inventory_status(agent: AgentVersion) -> str:
    """Read-only snapshot inventory, never claims a fresh gateway validation."""
    try:
        pins = pins_of(agent)
    except ModelVersionError:
        return "invalid_lock"
    if pins:
        return "locked_not_revalidated"
    return "not_applicable" if _model_path(agent, settings) == "model_free" else "legacy_unverified"


def request_evidence(alias: str) -> dict[str, Any]:
    """Non-secret provenance for MODEL_REQUEST; never upgrades legacy evidence."""
    plan = _ACTIVE.get()
    if plan is None:
        return {"status": "unscoped_development"}
    if plan.status == "managed_remote_synthetic":
        return {"status": plan.status, "pin": None, "remote_declaration": plan.local_evidence}
    if plan.status == "managed_local_locked":
        return {"status": plan.status, "pin": None, "local_manifest": plan.local_evidence}
    pin = plan.pins.get(alias)
    return {"status": plan.status, "pin": pin.model_dump() if pin is not None else None}
