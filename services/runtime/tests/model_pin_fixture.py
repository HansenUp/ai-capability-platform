"""Synthetic atomic version contract shared by model integration fixtures."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import httpx

from runtime.model_versions import ModelPin

_spec = importlib.util.spec_from_file_location(
    "test_atomic_model_guard", Path(__file__).resolve().parents[3] / "services/model-gateway/version_contract.py"
)
assert _spec and _spec.loader
_guard = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _guard
_spec.loader.exec_module(_guard)


class PinFixture:
    def __init__(self, aliases: dict[str, str]):
        self.routes = _guard.AtomicModelRoutes()
        for alias, model in aliases.items():
            deployment_id = "test-" + hashlib.sha256((alias + ":" + model).encode()).hexdigest()[:24]
            self.routes.register(alias, deployment_id, model, "synthetic-test-version-1")

    def info(self) -> dict[str, Any]:
        return self.routes.model_info()

    def config(self) -> dict[str, Any]:
        return {"model_versions": {entry["model_name"]: self.pin(entry["model_name"]) for entry in self.info()["data"]}}

    def pin(self, alias: str) -> dict[str, Any]:
        entry = next(entry for entry in self.info()["data"] if entry["model_name"] == alias)
        version = entry["model_info"]["platform_version"]
        return ModelPin(
            alias=alias,
            provider_model=entry["litellm_params"]["model"],
            provider_version=version["provider_version"],
            deployment_id=version["deployment_id"],
            route_sha256=version["route_sha256"],
        ).model_dump()

    def check(self, request: httpx.Request) -> None:
        # Standalone adapter unit tests are not published Runs. Published requests
        # always carry the pin and are admitted by the actual reference guard.
        if request.headers.get("X-Model-Version-Pin"):
            self.routes.capture(
                json.loads(request.content), request.headers.get("X-Model-Version-Pin"), request.headers.get("X-Model-Version-Protocol")
            )
