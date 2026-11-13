"""Bounded synthetic TXT provenance; replay keeps actual text, never only a name.

This is the existing explicit continuation upload path, not an artifact store or
malware/DLP service. Metadata contains hashes; text remains in the owner-confirmed
frozen input. Reuse must reauthorize the original source before each operation.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api import conversations
from runtime.api.auth import Principal
from runtime.api.synthetic_attachments import SCANNER, AttachmentBody, accepted
from runtime.quality import common
from runtime.run.invariant import message_hash
from runtime.state import db

SCHEMA = "quality-synthetic-attachments-v1"
MAX_BYTES = 4096
MAX_INPUT = 16000


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="strict")).hexdigest()


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _parse(value: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(value, object_pairs_hook=_pairs)
    except (ValueError, TypeError):
        if value.lstrip().startswith("{") and ("isolated-continuation-v1" in value or '"synthetic_attachments"' in value):
            raise HTTPException(409, "attachment input evidence invalid") from None
        return None
    if not isinstance(parsed, dict):
        return None
    if parsed.get("protocol") == "isolated-continuation-v1" or "synthetic_attachments" in parsed:
        return parsed
    return None


def _documents(value: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from runtime.api.quality_capture import clean

    parsed = _parse(value)
    if (
        parsed is None
        or set(parsed) != {"protocol", "conversation_id", "question", "selected_history", "synthetic_attachments", "attachment_scanner"}
        or parsed["protocol"] != "isolated-continuation-v1"
        or parsed["attachment_scanner"] != SCANNER
        or parsed["selected_history"] != []
        or not isinstance(parsed["question"], str)
        or not isinstance(parsed["conversation_id"], str)
        or len(value) > MAX_INPUT
    ):
        raise HTTPException(409, "attachment quality requires a single bounded public question without history")
    if clean(parsed["question"]) != parsed["question"]:
        raise HTTPException(409, "attachment question requires redaction; recapture public synthetic text")
    documents = parsed["synthetic_attachments"]
    if not isinstance(documents, list) or len(documents) > 3:
        raise HTTPException(409, "attachment quality count invalid")
    items: list[dict[str, Any]] = []
    names: set[str] = set()
    for document in documents:
        if not isinstance(document, dict) or set(document) != {"name", "sha256", "text"}:
            raise HTTPException(409, "attachment document evidence invalid")
        name, text = document["name"], document["text"]
        if not isinstance(name, str) or not isinstance(text, str):
            raise HTTPException(409, "attachment document evidence invalid")
        try:
            size = len(text.encode("utf-8", errors="strict"))
            if size > MAX_BYTES or name in names or clean(name) != name or clean(text) != text:
                raise HTTPException(409, "attachment text is outside bounded public capture policy")
            rebuilt = accepted([AttachmentBody(name=name, text=text)])[0]
        except (ValueError, UnicodeError):
            raise HTTPException(409, "attachment text evidence invalid") from None
        if rebuilt != document:
            raise HTTPException(409, "attachment text digest changed")
        names.add(name)
        items.append({"name": name, "sha256": document["sha256"], "bytes": size})
    return parsed, items


async def capture(session: AsyncSession, run: db.Run, principal: Principal, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return metadata only for the authenticated, executed upload snapshot."""
    common.human(principal)
    if run.tenant_id != principal.tenant_id or run.subject != principal.subject:
        raise HTTPException(404, "attachment quality source unavailable")
    if len(messages) != 1 or set(messages[0]) != {"role", "content"} or messages[0].get("role") != "user":
        raise HTTPException(409, "attachment quality requires one user input")
    value = messages[0].get("content")
    if not isinstance(value, str):
        raise HTTPException(409, "attachment quality input invalid")
    saved = await session.scalar(
        select(db.ContinuationInput).where(db.ContinuationInput.run_id == run.run_id).execution_options(populate_existing=True)
    )
    reserved = _parse(value)
    if saved is None:
        if reserved is not None:
            raise HTTPException(409, "attachment input has no authoritative upload registration")
        return None
    conversations.enabled()
    await session.refresh(run)
    agent = await common.authorize_agent(session, principal, run.agent_id, run.agent_version)
    await session.refresh(agent)
    if not isinstance(agent.config, dict) or agent.config.get("data_class", "public") != "public":
        raise HTTPException(409, "attachment quality requires public source classification")
    if run.state != "completed" or saved.composed != value or saved.selected_run_ids != [] or run.session_id != saved.conversation_id:
        raise HTTPException(409, "attachment source snapshot unavailable")
    parsed, items = _documents(value)
    attempt = await session.get(db.WorkbenchAttempt, saved.attempt_id, populate_existing=True)
    first = await session.get(db.RunEventRow, (run.run_id, 1), populate_existing=True)
    source = await session.get(db.RunInput, run.run_id, populate_existing=True)
    if (
        attempt is None
        or attempt.action != "create"
        or attempt.run_id != run.run_id
        or attempt.create_agent != run.agent_id
        or attempt.create_version != run.agent_version
        or first is None
        or first.type != "run.created"
        or first.payload.get("attachments")
        or first.payload.get("inherited_taint")
        or source is None
        or source.messages != messages
        or source.fingerprint != message_hash(messages)
        or first.payload.get("initial_messages_hash") != source.fingerprint
        or first.payload.get("workbench_attempt_id") != attempt.attempt_id
        or first.payload.get("workbench_snapshot_hash") != attempt.create_snapshot
        or first.payload.get("workbench_value_hmac") != attempt.value_hmac
        or any(
            first.payload.get(key) != expected
            for key, expected in {
                "agent_id": run.agent_id,
                "agent_version": run.agent_version,
                "subject": run.subject,
                "model_alias": run.model_alias,
            }.items()
        )
        or parsed["conversation_id"] != saved.conversation_id
        or parsed["question"] != saved.question
    ):
        raise HTTPException(409, "attachment source registration binding invalid")
    quality_source = first.payload.get("quality_source", {})
    if not isinstance(quality_source, dict) or any(
        quality_source.get(key) != current for key, current in common.source_binding(agent).items() if key != "agent_revision"
    ):
        raise HTTPException(409, "attachment source candidate changed")
    await session.get(db.Conversation, saved.conversation_id, populate_existing=True)
    actual, _ = await conversations.execution(session, attempt, saved.question, principal)
    if actual != value:
        raise HTTPException(409, "attachment source upload changed")
    if not items:
        return None
    metadata = {
        "schema": SCHEMA,
        "scanner": SCANNER,
        "source_run_id": run.run_id,
        "source_attempt_id": saved.attempt_id,
        "conversation_id": saved.conversation_id,
        "composed_sha256": _hash(value),
        "question_sha256": _hash(saved.question),
        "items": items,
    }
    return metadata | {"evidence_digest": common.digest(metadata)}


def replay_input(case: dict[str, Any]) -> str:
    """Validate frozen bytes; caller must also recheck current source authority."""
    value, evidence = case.get("input"), case.get("attachment_evidence")
    if not isinstance(value, str) or not isinstance(evidence, dict):
        raise HTTPException(409, "frozen attachment evidence unavailable")
    parsed, items = _documents(value)
    expected_keys = {
        "schema",
        "scanner",
        "source_run_id",
        "source_attempt_id",
        "conversation_id",
        "composed_sha256",
        "question_sha256",
        "items",
        "evidence_digest",
    }
    if (
        set(evidence) != expected_keys
        or evidence.get("schema") != SCHEMA
        or evidence.get("scanner") != SCANNER
        or not isinstance(evidence.get("source_run_id"), str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", evidence["source_run_id"])
        or any(
            not isinstance(evidence.get(key), str) or not re.fullmatch(r"[a-f0-9-]{36}", evidence[key])
            for key in ("source_attempt_id", "conversation_id")
        )
        or evidence.get("composed_sha256") != _hash(value)
        or evidence.get("question_sha256") != _hash(parsed["question"])
        or evidence.get("conversation_id") != parsed["conversation_id"]
        or evidence.get("items") != items
        or not items
        or evidence.get("evidence_digest") != common.digest({key: val for key, val in evidence.items() if key != "evidence_digest"})
    ):
        raise HTTPException(409, "frozen attachment evidence changed")
    return value


async def recheck(session: AsyncSession, principal: Principal, evidence: dict[str, Any], input_text: str) -> None:
    replay_input({"input": input_text, "attachment_evidence": evidence})
    run = await session.get(db.Run, evidence["source_run_id"], populate_existing=True)
    if run is None:
        raise HTTPException(409, "attachment original source unavailable")
    current = await capture(session, run, principal, [{"role": "user", "content": input_text}])
    if current != evidence:
        raise HTTPException(409, "attachment original source changed")


async def recheck_service(session: AsyncSession, evidence: dict[str, Any], input_text: str, tenant_id: str, subject: str) -> None:
    """Recheck persisted report owner; never invent JWT, role or group claims.

    The authenticated service caller must obtain tenant/subject from the stored
    regression. Only an unrestricted or explicit identity ACL is provable here.
    """
    from runtime.api import agent_access, auth

    if (
        not isinstance(tenant_id, str)
        or not tenant_id
        or len(tenant_id) > 64
        or not isinstance(subject, str)
        or not subject.startswith("human:")
        or not subject.removeprefix("human:")
        or len(subject) > 128
        or any(ord(char) < 32 for char in tenant_id + subject)
    ):
        raise HTTPException(404, "attachment authoritative owner unavailable")
    conversations.enabled()
    replay_input({"input": input_text, "attachment_evidence": evidence})
    parsed, items = _documents(input_text)
    run = await session.get(db.Run, evidence["source_run_id"], populate_existing=True)
    if run is None or run.tenant_id != tenant_id or run.subject != subject:
        raise HTTPException(404, "attachment authoritative source unavailable")
    saved = await session.scalar(
        select(db.ContinuationInput).where(db.ContinuationInput.run_id == run.run_id).execution_options(populate_existing=True)
    )
    if (
        saved is None
        or run.state != "completed"
        or saved.attempt_id != evidence["source_attempt_id"]
        or saved.conversation_id != evidence["conversation_id"]
        or run.session_id != saved.conversation_id
        or saved.selected_run_ids != []
        or saved.composed != input_text
        or saved.digest != _hash(input_text)
        or saved.question != parsed["question"]
    ):
        raise HTTPException(409, "attachment authoritative upload changed")
    conversation = await session.get(db.Conversation, saved.conversation_id, populate_existing=True)
    attempt = await session.get(db.WorkbenchAttempt, saved.attempt_id, populate_existing=True)
    source = await session.get(db.RunInput, run.run_id, populate_existing=True)
    first = await session.get(db.RunEventRow, (run.run_id, 1), populate_existing=True)
    dimensions = {
        "protocol": "workbench-v1",
        "issuer": auth.settings.jwt_issuer,
        "audience": auth.settings.jwt_audience,
        "tenant_id": tenant_id,
        "subject": subject,
        "auth_method": "user",
    }
    expected_scope = hashlib.sha256(json.dumps(dimensions, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    messages = [{"role": "user", "content": input_text}]
    if (
        conversation is None
        or conversation.tenant_id != tenant_id
        or conversation.subject != subject
        or conversation.agent_id != run.agent_id
        or conversation.scope_id != expected_scope
        or attempt is None
        or attempt.scope_id != expected_scope
        or attempt.action != "create"
        or attempt.run_id != run.run_id
        or attempt.create_agent != run.agent_id
        or attempt.create_version != run.agent_version
        or not isinstance(attempt.value_hmac, str)
        or not isinstance(attempt.create_snapshot, str)
        or source is None
        or source.messages != messages
        or source.fingerprint != message_hash(messages)
        or first is None
        or first.type != "run.created"
        or first.payload.get("attachments")
        or first.payload.get("inherited_taint")
    ):
        raise HTTPException(409, "attachment authoritative registration invalid")
    expected_created = {
        "agent_id": run.agent_id,
        "agent_version": run.agent_version,
        "subject": subject,
        "model_alias": run.model_alias,
        "initial_messages_hash": source.fingerprint,
        "workbench_attempt_id": saved.attempt_id,
        "workbench_snapshot_hash": attempt.create_snapshot,
        "workbench_value_hmac": attempt.value_hmac,
    }
    if any(first.payload.get(key) != expected for key, expected in expected_created.items()):
        raise HTTPException(409, "attachment authoritative creation evidence changed")
    descriptor = {
        "scope_id": expected_scope,
        "action": "create",
        "run_id": run.run_id,
        "request_seq": 0,
        "value_hmac": attempt.value_hmac,
        "snapshot": attempt.create_snapshot,
        "continuation_digest": saved.digest,
    }
    if attempt.fingerprint != hashlib.sha256(json.dumps(descriptor, sort_keys=True, separators=(",", ":")).encode()).hexdigest():
        raise HTTPException(409, "attachment authoritative registration changed")
    agent = await session.scalar(
        select(db.AgentVersion)
        .where(
            db.AgentVersion.tenant_id == tenant_id, db.AgentVersion.agent_id == run.agent_id, db.AgentVersion.version == run.agent_version
        )
        .execution_options(populate_existing=True)
    )
    if agent is None or not isinstance(agent.config, dict) or agent.config.get("data_class", "public") != "public":
        raise HTTPException(409, "attachment authoritative candidate unavailable")
    quality_source = first.payload.get("quality_source", {})
    if not isinstance(quality_source, dict) or any(
        quality_source.get(key) != current for key, current in common.source_binding(agent).items() if key != "agent_revision"
    ):
        raise HTTPException(409, "attachment authoritative candidate changed")
    if agent_access.enabled():
        access = await session.scalar(
            select(agent_access.AgentAccess)
            .where(agent_access.AgentAccess.tenant_id == tenant_id, agent_access.AgentAccess.agent_id == run.agent_id)
            .execution_options(populate_existing=True)
        )
        if access is not None and (access.groups or access.roles or access.allowlist):
            if not {subject, subject.removeprefix("human:")}.intersection(access.allowlist):
                raise HTTPException(409, "attachment owner authorization requires current user claims")
    expected = {
        "schema": SCHEMA,
        "scanner": SCANNER,
        "source_run_id": run.run_id,
        "source_attempt_id": saved.attempt_id,
        "conversation_id": saved.conversation_id,
        "composed_sha256": saved.digest,
        "question_sha256": _hash(saved.question),
        "items": items,
    }
    if expected | {"evidence_digest": common.digest(expected)} != evidence:
        raise HTTPException(409, "attachment authoritative evidence changed")
