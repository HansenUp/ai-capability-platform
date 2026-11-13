"""Explicit remote synthetic semantic planning, never a Runtime execution Run."""
from __future__ import annotations

import asyncio
import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from ai_contract import builder_human_sources_v1 as sources
from runtime import net
from runtime.api import auth, workbench
from runtime.api.auth import Principal, current_principal
from runtime.llm.external_validation_v1 import ExternalValidationClient, ExternalValidationError, ValidationConfig

router = APIRouter(prefix="/v1/builder", tags=["builder"])
_lane = asyncio.Lock()
_transport = None  # Controlled transport injection for API tests only.


class SemanticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    protocol: Literal["builder-semantic-extract-v3", "builder-semantic-extract-v4"]
    bundle: dict


def semantic_version(protocol):
    if protocol == "builder-semantic-extract-v3":
        from ai_contract import builder_semantic_extract_v3
        return builder_semantic_extract_v3
    if protocol == "builder-semantic-extract-v4":
        from ai_contract import builder_semantic_extract_v4
        return builder_semantic_extract_v4
    raise ValueError("Unsupported semantic version")


@router.get("/semantic-provider")
async def provider(principal: Principal = Depends(current_principal)):
    """Read effective config/egress after fixture initialization, without inference."""
    workbench.user_scope(principal)
    if (auth.settings.runtime_env != "dev" or not auth.settings.auth_required
            or os.environ.get("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION") != "1"):
        raise HTTPException(503, "Synthetic external semantic validation disabled")
    semantic = semantic_version("builder-semantic-extract-v4")

    try:
        config = ValidationConfig.from_env()
    except ExternalValidationError:
        raise HTTPException(503, "Explicit semantic provider configuration unavailable") from None
    return {"protocol": "builder-semantic-provider-v1", "semantic_protocol": semantic.PROTOCOL,
            "semantic_contract_digest": semantic.contract_digest(), "requested_model": config.chat.model,
            "expected_response_model": config.chat.expected_response_model or config.chat.model,
            "egress_allowed": net.allowed(config.chat.base_url), "max_output_tokens": 512,
            "provider_request_sent": False, "read_only": True}


@router.post("/semantic-extract")
async def extract(body: SemanticRequest, principal: Principal = Depends(current_principal)):
    workbench.user_scope(principal)
    if (auth.settings.runtime_env != "dev" or not auth.settings.auth_required
            or os.environ.get("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION") != "1"):
        raise HTTPException(503, "Synthetic external semantic validation disabled")
    scope = body.bundle.get("scope")
    if (not isinstance(scope, dict) or scope.get("tenant_id") != principal.tenant_id
            or principal.subject != "human:" + str(scope.get("user_id"))):
        raise HTTPException(403, "Current human source binding required")
    semantic = semantic_version(body.protocol)

    try:
        catalog = semantic.planning_source(body.bundle)
        config = ValidationConfig.from_env()
    except (ValueError, TypeError, KeyError):
        raise HTTPException(409, "Semantic source or explicit provider configuration unavailable") from None
    if _lane.locked():
        raise HTTPException(409, "Semantic inference lane busy; no request dispatched")
    result = {"protocol": body.protocol, "source_bundle_digest": sources.digest(body.bundle),
              "semantic_contract_digest": semantic.contract_digest(), "outcome": "failed",
              "raw_response": None, "extraction": None, "binding": None,
              "provider_identity": {"requested_model": config.chat.model, "response_model": None},
              "creates_run": False, "authorizes_actions": False}
    async with _lane:
        client = ExternalValidationClient(config, transport=_transport,
            response_observer=lambda raw: result.update(raw_response=raw))
        try:
            raw = await client.chat(
                [{"role": "system", "content": semantic.extraction_instructions()},
                 {"role": "user", "content": sources.canonical(catalog)}],
                max_tokens=512, enable_thinking=False,
                tools=[{"type": "function", "function": semantic.native_function()}])
            result["provider_identity"]["response_model"] = raw.get("model")
            calls = raw["choices"][0]["message"].get("tool_calls")
            if not isinstance(calls, list) or len(calls) != 1:
                raise ValueError("One semantic extraction required")
            call = calls[0]["function"]
            if call["name"] != semantic.native_function()["name"]:
                raise ValueError("Semantic function differs")
            wire = semantic.parse_model_arguments(call["arguments"])
            result["extraction"] = wire
            result["binding"] = semantic.bind_untrusted_extraction(body.bundle, wire)
            result["outcome"] = "completed"
        except ExternalValidationError as exc:
            result.update(outcome=exc.outcome, code=exc.code)
        except (ValueError, TypeError, KeyError, IndexError):
            result.update(outcome="failed", code="BUILDER_SEMANTIC_RESPONSE_INVALID")
    return result
