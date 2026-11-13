"""Independent candidate observations; not part of the frozen v4 planner."""
import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from runtime.api.auth import Principal, current_principal
from runtime.api.builder_rag_profiles import evidence
from runtime.api.draft_debug import DebugRoute, DEBUG_422
from runtime.execution import builder_rag_candidates as candidates
from runtime.state import db

router = APIRouter(prefix="/v1/builder/rag", tags=["Builder RAG observations"], route_class=DebugRoute, responses={422: DEBUG_422})


@router.get("/candidate-profiles")
async def profiles(request: Request, principal: Principal = Depends(current_principal),
                   query: Annotated[str | None, Query(min_length=1, max_length=2000)] = None):
    if set(request.query_params) - {"query"} or len(request.query_params.getlist("query")) > 1:
        raise HTTPException(422, "RAG candidates accept at most one bounded query")
    try:
        async with asyncio.timeout(25):
            async with db.SessionLocal() as session:
                result = await candidates.collect(session, principal, query)
            result["evidence"] = evidence(principal)
            if len(candidates.canonical(result).encode()) > candidates.MAX_BYTES:
                raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
            return result
    except TimeoutError as exc:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_TIMEOUT"}) from exc


@router.get("/candidate-profiles-v2")
async def versioned_profiles(request: Request, principal: Principal = Depends(current_principal),
                            generation: Annotated[str, Query(min_length=1, max_length=32)] = "",
                            query: Annotated[str, Query(min_length=1, max_length=2000)] = ""):
    from runtime.execution import builder_rag_candidates_v2 as versioned
    if (request.headers.get("transfer-encoding") or request.headers.get("content-length", "0") != "0"
            or set(request.query_params) != {"query", "generation"}
            or any(len(request.query_params.getlist(key)) != 1 for key in ("query", "generation"))):
        raise HTTPException(422, "Explicit generation and bounded query required")
    try:
        async with asyncio.timeout(25):
            async with db.SessionLocal() as session:
                result = await versioned.collect(session, principal, generation=generation, query=query)
            result["evidence"] = evidence(principal)
            if len(candidates.canonical(result).encode()) > versioned.MAX_BYTES:
                raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
            return result
    except TimeoutError as exc:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_TIMEOUT"}) from exc


@router.get("/candidate-profiles-v3")
async def versioned_profiles_v3(request: Request, principal: Principal = Depends(current_principal),
                            generation: Annotated[str, Query(min_length=1, max_length=32)] = "",
                            query: Annotated[str, Query(min_length=1, max_length=2000)] = ""):
    from runtime.execution import builder_rag_candidates_v3 as versioned
    if (request.headers.get("transfer-encoding") or request.headers.get("content-length", "0") != "0"
            or set(request.query_params) != {"query", "generation"}
            or any(len(request.query_params.getlist(key)) != 1 for key in ("query", "generation"))):
        raise HTTPException(422, "Explicit generation and bounded query required")
    try:
        async with asyncio.timeout(25):
            async with db.SessionLocal() as session:
                result = await versioned.collect(session, principal, generation=generation, query=query)
            result["evidence"] = evidence(principal)
            if len(candidates.canonical(result).encode()) > versioned.MAX_BYTES:
                raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
            return result
    except TimeoutError as exc:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_TIMEOUT"}) from exc
