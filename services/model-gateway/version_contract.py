"""Small atomic-model-version-v1 reference guard for local integration tests.

This is not a deployed gateway or provider integration. Stock LiteLLM must not
advertise this protocol unless its completion admission actually uses an atomic
capture equivalent to this guard. Frozen routes cannot be overwritten in place.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any

PROTOCOL = "atomic-model-version-v1"


class VersionConflict(ValueError):
    pass


@dataclass(frozen=True)
class FrozenDeployment:
    deployment_id: str
    provider_model: str
    provider_version: str
    route_sha256: str
    provider_route_json: str = field(repr=False)


class AtomicModelRoutes:
    """Content-bound deployment registry. Capture returns an immutable value.

    Route changes require a new deployment_id. Retiring a route blocks later
    admissions; it cannot mutate a route already captured by an in-flight call.
    A real gateway must perform capture and select these exact provider params
    before forwarding, never re-resolve the mutable alias afterward.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._aliases: dict[str, str] = {}
        self._deployments: dict[str, FrozenDeployment] = {}
        self._withdrawn: set[str] = set()

    def register(
        self,
        alias: str,
        deployment_id: str,
        provider_model: str,
        provider_version: str,
        *,
        provider_route: dict[str, Any] | None = None,
    ) -> FrozenDeployment:
        if any(
            re.search(r"(?:^|[-_:/\.])(latest|stable|default|current|rolling|main|master|production)(?:$|[-_:/\.])", value, re.I)
            for value in (provider_model, provider_version)
        ):
            raise VersionConflict("mutable provider labels cannot prove an immutable version")
        identity = {"deployment_id": deployment_id, "provider_model": provider_model, "provider_version": provider_version}
        route_json = json.dumps(provider_route or {}, sort_keys=True, separators=(",", ":"), allow_nan=False)
        bound = {"identity": identity, "provider_route": json.loads(route_json)}
        digest = hashlib.sha256(json.dumps(bound, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        deployment = FrozenDeployment(**identity, route_sha256=digest, provider_route_json=route_json)
        with self._lock:
            existing = self._deployments.get(deployment_id)
            if existing is not None and existing != deployment:
                raise VersionConflict("deployment_id cannot be reused for different provider parameters")
            if deployment_id in self._withdrawn:
                raise VersionConflict("withdrawn deployment cannot be resurrected")
            self._deployments[deployment_id] = deployment
            self._aliases[alias] = deployment_id
        return deployment

    def withdraw(self, deployment_id: str) -> None:
        with self._lock:
            self._withdrawn.add(deployment_id)

    def model_info(self) -> dict[str, Any]:
        with self._lock:
            result = []
            for alias, deployment_id in self._aliases.items():
                if deployment_id in self._withdrawn:
                    continue
                d = self._deployments[deployment_id]
                result.append(
                    {
                        "model_name": alias,
                        "litellm_params": {"model": d.provider_model},
                        "model_info": {
                            "id": d.deployment_id,
                            "platform_version": {
                                "protocol": PROTOCOL,
                                "immutable": True,
                                "deployment_id": d.deployment_id,
                                "provider_version": d.provider_version,
                                "route_sha256": d.route_sha256,
                            },
                        },
                    }
                )
            return {"data": result}

    def capture(self, body: dict[str, Any], pin: str | None, protocol: str | None) -> FrozenDeployment:
        with self._lock:
            deployment_id = body.get("model")
            deployment = self._deployments.get(deployment_id) if isinstance(deployment_id, str) else None
            if (
                protocol != PROTOCOL
                or deployment is None
                or deployment_id in self._withdrawn
                or pin != deployment.route_sha256
                or body.get("disable_fallbacks") is not True
                or body.get("fallbacks") != []
                or body.get("context_window_fallbacks") != []
            ):
                raise VersionConflict("model pin unavailable or mismatched; no completion admitted")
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
                raise VersionConflict("request cannot override frozen routing or add unverified gateway options")
            return deployment
