"""Explicit bounded synthetic quality admission; no inherited approval privilege."""
from __future__ import annotations

import os

from fastapi import HTTPException

from runtime.api import auth
from runtime.config import settings
from runtime.model_versions import _model_path
from runtime.state import db

POLICY = "local-governed-replay-v1"
SCOPE = "local-governed-interactive-and-synthetic-write-quality-v1"


def enabled(agent: db.AgentVersion) -> bool:
    return "quality_governed" in (agent.config or {})


def kind_of(agent: db.AgentVersion) -> str | None:
    if not enabled(agent):
        return None
    cfg = agent.config or {}
    if cfg.get("quality_governed") != {"policy": POLICY}:
        raise HTTPException(409, "explicit governed quality policy required")
    if (os.environ.get("RUNTIME_GOVERNED_QUALITY") != "1" or auth.settings.runtime_env != "dev"
            or not auth.settings.auth_required or db.engine.url.get_backend_name() != "sqlite"):
        raise HTTPException(503, "local governed quality profile unavailable")
    if (agent.harness != "mock" or _model_path(agent, settings) != "model_free"
            or cfg.get("data_class", "public") != "public" or agent.retrieval_config
            or any(key in cfg for key in ("local_generation", "synthetic_rag", "quality_tools"))
            or any(cfg.get(key) for key in ("skills", "hooks", "resource_mounts", "knowledge", "retrieval", "rag",
                                           "discovery", "summaries", "parallel_tool_calls"))):
        raise HTTPException(409, "governed quality supports one public synthetic execution source")
    if "draft_lifecycle" in cfg and "draft_tools" not in cfg and cfg.get("tools") == []:
        from runtime.execution.draft_lifecycle import validate_interactive

        if validate_interactive(agent):
            return "interactive"
    if "draft_tools" in cfg and "draft_lifecycle" not in cfg:
        from runtime.execution.draft_tools import bounded, validate_specs

        if bounded(agent):
            validate_specs(agent)
            return "write"
    raise HTTPException(409, "governed quality requires one explicit interactive or synthetic write profile")


def clean_input(agent: db.AgentVersion, text: str) -> None:
    if kind_of(agent) is None:
        return
    from runtime.api.quality_capture import clean

    if not isinstance(text, str) or clean(text) != text:
        raise HTTPException(409, "governed quality requires unchanged public synthetic input")
