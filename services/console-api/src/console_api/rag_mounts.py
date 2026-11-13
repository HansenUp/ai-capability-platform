"""Bound terminal-human authorization for local synthetic indexed RAG references."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from fastapi import HTTPException, Request

from console_api.auth import Operator
from console_api.capability_catalog import _identity, _runtime_base, _token

_transport: httpx.AsyncBaseTransport | None = None


async def _validate_config(config: dict[str, Any], op: Operator, request: Request, *, timeout: float = 5) -> str | None:
    if "synthetic_rag" not in config:
        return None
    reference = config.get("synthetic_rag")
    generation = reference.get("generation") if isinstance(reference, dict) else None
    target14 = isinstance(generation, dict) and generation.get("policy") == "bounded-cited-chat-json-14b-v4"
    # Cold verification of the independently locked 14B assets is read-only
    # authorization work; it needs the same bounded window as template reads.
    if target14:
        timeout = max(timeout, 75)
    token = _token(request)
    await _identity(token, op)
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=_transport, follow_redirects=False) as client:
            result = await client.post(
                _runtime_base() + "/v1/rag/validate",
                headers={"Authorization": "Bearer " + token},
                json={"config": config},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "RAG authorization source unavailable") from exc
    if result.status_code != 200:
        raise HTTPException(
            result.status_code if result.status_code in {401, 403, 404, 409, 422, 503} else 502,
            "RAG indexed reference not accepted by current authorization source",
        )
    if len(result.content) > 16384:
        raise HTTPException(502, "RAG validation response invalid")
    try:
        value = result.json()
    except ValueError as exc:
        raise HTTPException(502, "RAG validation response invalid") from exc
    if not isinstance(value, dict) or value.get("protocol") != "synthetic-rag-v1" or value.get("reference") != config["synthetic_rag"]:
        raise HTTPException(502, "RAG validation reference mismatch")
    if target14:
        await _identity(token, op)
    return token


async def _validate_kb_config(config: dict[str, Any], op: Operator, request: Request, *, timeout: float = 5) -> str | None:
    """R-KB mounts validate through the KB authority (POST /v1/rag/kb/validate): authorization,
    drift, budget and risk rejections carry stable KB_* codes and a denial audit row there."""
    if "synthetic_rag_kb" not in config:
        return None
    token = _token(request)
    await _identity(token, op)
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=_transport, follow_redirects=False) as client:
            result = await client.post(
                _runtime_base() + "/v1/rag/kb/validate",
                headers={"Authorization": "Bearer " + token},
                json={"config": config},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "knowledge base authorization source unavailable") from exc
    if result.status_code != 200:
        detail: str | None = None
        try:
            body = result.json()
            detail = body.get("detail") if isinstance(body, dict) else None
        except ValueError:
            detail = None
        raise HTTPException(
            result.status_code if result.status_code in {401, 403, 404, 409, 422, 503} else 502,
            detail or "knowledge base mount not accepted by current authorization source",
        )
    if len(result.content) > 16384:
        raise HTTPException(502, "knowledge base validation response invalid")
    try:
        value = result.json()
    except ValueError as exc:
        raise HTTPException(502, "knowledge base validation response invalid") from exc
    if (
        not isinstance(value, dict)
        or value.get("protocol") != "synthetic-kb-mount-v1"
        or value.get("reference") != config["synthetic_rag_kb"]
    ):
        raise HTTPException(502, "knowledge base validation reference mismatch")
    return token


async def validate_config(config: dict[str, Any], op: Operator, request: Request, *, timeout: float = 5) -> str | None:
    if "synthetic_rag_kb" in config:
        return await _validate_kb_config(config, op, request, timeout=timeout)
    reference = config.get("synthetic_rag")
    generation = reference.get("generation") if isinstance(reference, dict) else None
    if isinstance(generation, dict) and generation.get("policy") == "bounded-cited-chat-json-14b-v4":
        try:
            async with asyncio.timeout(75):
                return await _validate_config(config, op, request, timeout=timeout)
        except TimeoutError as exc:
            raise HTTPException(502, "RAG authorization source unavailable") from exc
    return await _validate_config(config, op, request, timeout=timeout)
