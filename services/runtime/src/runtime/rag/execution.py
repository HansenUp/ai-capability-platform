"""Current signed-human authorization for one-shot model-free extractive RAG."""

from __future__ import annotations

import math
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field, replace
from typing import Any

from fastapi import HTTPException

from ai_contract import DoneEvent, Event, TextEvent, UsageEvent
from runtime.api import auth
from runtime.config import settings
from runtime.model_versions import _model_path
from runtime.rag.retrieval import RagError, RetrievalResult, config_of, retrieve
from runtime.state.db import AgentVersion


def validate_agent(agent: AgentVersion) -> None:
    """Reject unimplemented auxiliary behavior rather than silently omitting it."""
    if config_of(agent.config) is None:
        return
    cfg = agent.config or {}
    if _model_path(agent, settings) != "model_free":
        raise RagError("RAG_PROFILE_UNSUPPORTED", "synthetic RAG requires a model-free adapter")
    if (
        cfg.get("tools", ["echo"]) != []
        or agent.retrieval_config
        or any(
            cfg.get(key) for key in ("skills", "hooks", "resource_mounts", "knowledge", "retrieval", "discovery", "summaries", "user_input")
        )
    ):
        raise RagError("RAG_CONTEXT_UNSUPPORTED", "synthetic RAG does not support auxiliary or interactive context")
    if cfg.get("data_class", "public") != "public":
        raise RagError("RAG_CONTEXT_UNSUPPORTED", "synthetic RAG supports explicitly synthetic public documents only")


def kb_reference_of(agent: AgentVersion):
    """KB mount presence probe; shape errors are stable rejections, never silent fallbacks (B2 handoff ②)."""
    from runtime.rag import kb

    if not (agent.config or {}).get("synthetic_rag_kb"):
        return None
    try:
        return kb.reference_of(agent.config)
    except kb.KbError as exc:
        raise RagError(exc.code, str(exc)) from exc


@dataclass(frozen=True)
class _KbRuntimeReference:
    """Adapter so the shared runner (which reads ``reference.generation``) can host a KB reference."""

    kb: Any
    generation: None = None


@dataclass(frozen=True)
class KbRetrievalResult(RetrievalResult):
    """KB-mounted extractive result; ``payload`` is the authoritative KB recall payload."""

    kb_payload: dict[str, Any] = field(default_factory=dict, repr=False)

    def payload(self) -> dict[str, Any]:
        return dict(self.kb_payload)


def _kb_agent_constraints(agent: AgentVersion) -> None:
    """Same auxiliary-behavior honesty as validate_agent, adapted to the KB mount contract
    (model-free, no auxiliary context; ACL/drift/budget stay with kb.validate_reference)."""
    cfg = agent.config or {}
    if _model_path(agent, settings) != "model_free":
        raise RagError("RAG_PROFILE_UNSUPPORTED", "knowledge base mounts require a model-free adapter")
    if (
        cfg.get("tools", ["echo"]) not in ([], ["echo"])
        or agent.retrieval_config
        or any(cfg.get(key) for key in ("skills", "hooks", "resource_mounts", "knowledge", "retrieval", "discovery", "summaries", "user_input"))
    ):
        raise RagError("RAG_CONTEXT_UNSUPPORTED", "knowledge base mounts do not support auxiliary or interactive context")
    if cfg.get("data_class", "public") != "public":
        raise RagError("RAG_CONTEXT_UNSUPPORTED", "knowledge base mounts support explicitly synthetic public documents only")


async def kb_expected(
    agent: AgentVersion, query: str, principal: auth.Principal | None = None, *, preflight: bool = True
) -> KbRetrievalResult:
    """Deterministic KB recall for a mounted agent: same validate authority as save preflight
    (skippable only for service-side evidence recompute that already verified the stored
    subject), then full recomputation over the frozen version payload. Shared by run execution
    and quality evidence verification so both stay byte-identical."""
    from runtime.rag import kb
    from runtime.rag.retrieval import NO_MATCH
    from runtime.state import db

    reference = kb_reference_of(agent)
    if reference is None:
        raise RagError("KB_REFERENCE_INVALID", "knowledge base mount reference required")
    _kb_agent_constraints(agent)
    try:
        async with db.SessionLocal() as session:
            if preflight and principal is not None:
                await kb.validate_reference(session, principal, agent.config, agent=agent)
            row = await session.get(kb.RagKbIndexVersion, (reference.kb_id, reference.version), populate_existing=True)
            if row is None:
                raise RagError("KB_INDEX_NOT_READY", "knowledge base index version not built")
            if row.index_digest != reference.index_digest:
                raise RagError("KB_FINGERPRINT_DRIFT", "knowledge base index fingerprint drifted; re-pin the current version")
            # Single member-resolution path (QR03): the version's own frozen member set/order,
            # so this stays byte-identical to validate/recall/rollback (no second implementation).
            kb.verify_version(row, await kb.version_members(session, row))
            mode = "hybrid" if (row.vector_index is not None or row.neural_index is not None) else "keyword"
            payload = kb.recall(row, kb.RecallRequest(query=query, mode=mode, k=reference.top_k))
    except HTTPException as exc:
        raise RagError((exc.headers or {}).get("X-KB-Code", "KB_SOURCE_UNAVAILABLE"), f"knowledge base mount rejected: {exc.detail}") from exc
    except kb.KbError as exc:
        raise RagError(exc.code, str(exc)) from exc
    citations = [
        {
            "kb_id": payload["kb_id"],
            "kb_version": payload["version"],
            "index_digest": payload["index_digest"],
            "kb_doc_id": item["kb_doc_id"],
            "filename": item["filename"],
            "ordinal": item["ordinal"],
            "chunk_id": item["chunk_id"],
            "chunk_sha256": item["chunk_sha256"],
            "start": item["start"],
            "end": item["end"],
            "text": item["text"],
        }
        for item in payload["results"]
    ]
    return KbRetrievalResult(
        reference=_KbRuntimeReference(reference),
        query_sha256=payload["query_sha256"],
        citations=citations,
        answer=citations[0]["text"] if citations else NO_MATCH,
        pipeline=None,
        kb_payload=payload,
    )


async def prepare(
    agent: AgentVersion, messages: list[dict[str, Any]], credential: str | None, subject: str | None = None
) -> RetrievalResult | None:
    kb_reference = kb_reference_of(agent) if config_of(agent.config) is None else None
    if kb_reference is None and config_of(agent.config) is None:
        return None
    if len(messages) != 1 or set(messages[0]) != {"role", "content"} or messages[0].get("role") != "user":
        raise RagError("RAG_INPUT_UNSUPPORTED", "synthetic RAG requires a single plain user query")
    query = messages[0].get("content")
    if not isinstance(query, str):
        raise RagError("RAG_INPUT_UNSUPPORTED", "synthetic RAG requires plain text")
    principal = await current_principal(agent, credential, subject)
    if kb_reference is not None:  # R-KB dispatch: the agent run consumes the KB index version (B2 handoff ②)
        return await kb_expected(agent, query, principal)
    validate_agent(agent)
    try:
        return await retrieve(agent.config or {}, query, principal)
    except HTTPException as exc:
        raise RagError("RAG_SOURCE_UNAVAILABLE", "RAG document unavailable or index integrity check failed") from exc


async def current_principal(agent: AgentVersion, credential: str | None, subject: str | None = None) -> auth.Principal:
    if not credential or not auth.settings.auth_required:
        raise RagError("RAG_IDENTITY_INVALID", "signed terminal human required")
    try:
        claims = await auth.verify_jwt(credential)
        expiry = claims.get("exp")
        if isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or not math.isfinite(expiry) or expiry <= time.time():
            raise ValueError("expired")
        principal = replace(auth.principal_from_claims(claims), token=credential)
        if principal.tenant_id != agent.tenant_id or (subject is not None and principal.subject != subject):
            raise ValueError("scope mismatch")
    except (HTTPException, ValueError, KeyError, TypeError) as exc:
        raise RagError("RAG_IDENTITY_INVALID", "RAG user identity unavailable or expired") from exc
    return principal


async def validate(agent: AgentVersion, credential: str | None, subject: str | None = None) -> None:
    reference = config_of(agent.config)
    if reference is None:
        if kb_reference_of(agent) is not None:  # R-KB dispatch: publish/run gates enforce the same KB authority
            from runtime.rag import kb
            from runtime.state import db

            principal = await current_principal(agent, credential, subject)
            async with db.SessionLocal() as session:
                try:
                    await kb.validate_reference(session, principal, agent.config, agent=agent)
                except HTTPException as exc:
                    raise RagError((exc.headers or {}).get("X-KB-Code", "KB_SOURCE_UNAVAILABLE"), f"knowledge base mount rejected: {exc.detail}") from exc
        return
    validate_agent(agent)
    from runtime.rag.generation_policy import validate_reference

    validate_reference(reference)
    principal = await current_principal(agent, credential, subject)
    from runtime.rag.ingestion import authorized_document
    from runtime.state import db

    async with db.SessionLocal() as session:
        try:
            document = await authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
            if reference.search is not None:
                from runtime.rag.vectors import VectorIndexError

                try:
                    if reference.search.neural is not None:
                        from runtime.rag.neural_index import verify_for_reference as verify_neural_reference

                        await verify_neural_reference(session, document, reference.search.vector_index_digest, reference.search.neural)
                    else:
                        from runtime.rag.vectors import verify_for_reference

                        await verify_for_reference(session, document, reference.search.vector_index_digest)
                except VectorIndexError as exc:
                    raise RagError(exc.code, "RAG vector index unavailable or invalid") from exc
        except HTTPException as exc:
            raise RagError("RAG_SOURCE_UNAVAILABLE", "RAG document unavailable or index integrity check failed") from exc


async def turn(result: RetrievalResult, run_id: str) -> AsyncGenerator[Event, None]:
    """Use normal runner output guard/ledger; no provider invocation or billed usage."""
    yield TextEvent(delta=result.answer)
    generation = (result.pipeline or {}).get("generation")
    if generation is not None:
        manifest = generation["model_manifest"]
        yield UsageEvent(
            model=manifest.get("model_id", "local-generative-rag-v4"),
            input_tokens=generation["input_tokens"],
            output_tokens=generation["output_tokens"],
        )
    else:
        yield UsageEvent(model="local-synthetic-extractive-v1")
    yield DoneEvent(run_id=run_id, stop_reason="end_turn")
