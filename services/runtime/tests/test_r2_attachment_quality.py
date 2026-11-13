"""Executed synthetic uploads become bounded, reauthorized quality baselines."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from test_f2_conversations import isolated as isolated  # noqa: F401
from test_s7_run_api import _admin, _publish, _user, _wait
from test_s7_run_api import idp as idp  # noqa: F401

from runtime.api.auth import Principal
from runtime.quality import attachment_evidence as attachments
from runtime.state import db


@pytest.fixture
def uploaded(client, idp):  # noqa: F811
    name = "attachment-quality-" + uuid4().hex[:12]
    headers = _user(idp, name)
    principal = Principal(subject="human:u-" + name, tenant_id="default", auth_method="user", token=headers["Authorization"][7:])
    agent = _publish(client, {"tools": [], "data_class": "public"}, _admin(idp))
    body = {
        "attempt_id": str(uuid4()),
        "agent_id": agent,
        "text": "请回答本地文档内容",
        "conversation_id": str(uuid4()),
        "synthetic_attachments": [{"name": "manual.txt", "text": "合成设备保修三十个月。"}],
    }
    registered = client.post("/v1/workbench/create-attempts", headers=headers, json=body)
    assert registered.status_code == 200, registered.text
    row = registered.json()
    done = client.post(
        f"/v1/workbench/attempts/{row['attempt_id']}/execute",
        headers=headers,
        json={"revision": row["revision"], "fingerprint": row["fingerprint"], "value": body["text"]},
    )
    assert done.status_code == 200, done.text
    _wait(client, row["run_id"], headers, "completed")
    return principal, row


async def read(session, row, principal):
    run = await session.get(db.Run, row["run_id"])
    initial = await session.get(db.RunInput, row["run_id"])
    return await attachments.capture(session, run, principal, initial.messages), initial.messages[0]["content"]


def test_actual_uploaded_text_captured_and_replayed_not_just_filename(client, uploaded):
    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            evidence, value = await read(session, row, principal)
            assert evidence["schema"] == attachments.SCHEMA
            assert evidence["items"][0]["bytes"] > 0
            assert "合成设备" not in json.dumps(evidence, ensure_ascii=False)
            assert "text" not in evidence["items"][0]
            assert attachments.replay_input({"input": value, "attachment_evidence": evidence}) == value
            assert "合成设备保修三十个月。" in value
            await attachments.recheck(session, principal, evidence, value)

    client.portal.call(verify)


@pytest.mark.parametrize("changed", ["owner", "tenant", "source_deleted", "attempt", "input_hash", "candidate", "conversation"])
def test_source_authority_and_provenance_rechecked(client, uploaded, changed):
    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            evidence, value = await read(session, row, principal)
            current = principal
            if changed == "owner":
                current = replace(principal, subject="human:other")
            elif changed == "tenant":
                current = replace(principal, tenant_id="foreign")
            elif changed == "source_deleted":
                await session.delete(await session.get(db.Run, row["run_id"]))
            elif changed == "attempt":
                saved = await session.get(db.WorkbenchAttempt, row["attempt_id"])
                saved.fingerprint = "0" * 64
            elif changed == "input_hash":
                event = await session.get(db.RunEventRow, (row["run_id"], 1))
                event.payload = event.payload | {"initial_messages_hash": "0" * 64}
            elif changed == "conversation":
                saved = await session.get(db.ContinuationInput, row["attempt_id"])
                conversation = await session.get(db.Conversation, saved.conversation_id)
                conversation.subject = "human:other"
            else:
                run = await session.get(db.Run, row["run_id"])
                from runtime.quality import common

                agent = await common.authorize_agent(session, principal, run.agent_id, run.agent_version)
                agent.system_prompt += " changed"
            await session.commit()
            with pytest.raises(HTTPException):
                await attachments.recheck(session, current, evidence, value)

    client.portal.call(verify)


def test_agent_revocation_denies_frozen_attachment_reuse(client, uploaded, monkeypatch):
    from runtime.api.agent_access import AgentAccess

    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            evidence, value = await read(session, row, principal)
            run = await session.get(db.Run, row["run_id"])
            session.add(AgentAccess(tenant_id=run.tenant_id, agent_id=run.agent_id, groups=[], roles=[], allowlist=["human:other"]))
            await session.commit()
            monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
            with pytest.raises(HTTPException) as error:
                await attachments.recheck(session, principal, evidence, value)
            assert error.value.status_code == 404

    client.portal.call(verify)


@pytest.mark.parametrize("change", ["text", "hash", "scanner", "history", "secret", "pii", "oversize", "duplicate", "filename"])
def test_frozen_text_or_metadata_changes_never_replay(client, uploaded, change):
    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            evidence, value = await read(session, row, principal)
            metadata, parsed = deepcopy(evidence), json.loads(value)
            if change == "hash":
                metadata["items"][0]["sha256"] = "0" * 64
            elif change == "scanner":
                parsed["attachment_scanner"] = "trust-me"
            elif change == "history":
                parsed["selected_history"] = [{"run_id": "private"}]
            elif change == "duplicate":
                parsed["synthetic_attachments"] *= 2
            elif change == "filename":
                parsed["synthetic_attachments"][0]["name"] = "../manual.txt"
            else:
                parsed["synthetic_attachments"][0]["text"] = {
                    "text": "changed",
                    "secret": "password=example",
                    "pii": "alice@example.test",
                    "oversize": "中" * 1400,
                }[change]
            tampered = value if change == "hash" else json.dumps(parsed, ensure_ascii=False, sort_keys=True)
            with pytest.raises(HTTPException):
                attachments.replay_input({"input": tampered, "attachment_evidence": metadata})

    client.portal.call(verify)


def test_protocol_looking_input_without_upload_registration_is_rejected(client, uploaded):
    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            _, value = await read(session, row, principal)
            fake = db.Run(
                run_id="run_" + uuid4().hex[:20],
                tenant_id=principal.tenant_id,
                subject=principal.subject,
                agent_id="unused",
                agent_version="1",
                model_alias="mock",
                state="completed",
            )
            with pytest.raises(HTTPException, match="authoritative upload"):
                await attachments.capture(session, fake, principal, [{"role": "user", "content": value}])
            assert await attachments.capture(session, fake, principal, [{"role": "user", "content": "ordinary public question"}]) is None

    client.portal.call(verify)


def test_service_recheck_does_not_construct_or_impersonate_user(client, uploaded, monkeypatch):
    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            evidence, value = await read(session, row, principal)

            def forbidden(*args, **kwargs):
                raise AssertionError("service must not construct or use user capture")

            monkeypatch.setattr(attachments, "capture", forbidden)
            monkeypatch.setattr(attachments, "Principal", forbidden)
            await attachments.recheck_service(session, evidence, value, principal.tenant_id, principal.subject)

    client.portal.call(verify)


@pytest.mark.parametrize("change", ["tenant", "owner", "scope", "conversation", "registration", "creation", "input", "candidate"])
def test_service_recheck_authoritative_source_tampering_denied(client, uploaded, change):
    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            evidence, value = await read(session, row, principal)
            tenant, subject = principal.tenant_id, principal.subject
            saved = await session.get(db.ContinuationInput, row["attempt_id"])
            if change == "tenant":
                tenant = "foreign"
            elif change == "owner":
                subject = "human:other"
            elif change in {"scope", "conversation"}:
                conversation = await session.get(db.Conversation, saved.conversation_id)
                if change == "scope":
                    conversation.scope_id = "0" * 64
                else:
                    conversation.subject = "human:other"
            elif change == "registration":
                attempt = await session.get(db.WorkbenchAttempt, row["attempt_id"])
                attempt.fingerprint = "0" * 64
            elif change == "creation":
                event = await session.get(db.RunEventRow, (row["run_id"], 1))
                event.payload = event.payload | {"workbench_snapshot_hash": "0" * 64}
            elif change == "input":
                initial = await session.get(db.RunInput, row["run_id"])
                initial.fingerprint = "0" * 64
            else:
                run = await session.get(db.Run, row["run_id"])
                from runtime.quality import common

                agent = await common.authorize_agent(session, principal, run.agent_id, run.agent_version)
                agent.system_prompt += " changed"
            await session.commit()
            with pytest.raises(HTTPException):
                await attachments.recheck_service(session, evidence, value, tenant, subject)

    client.portal.call(verify)


@pytest.mark.parametrize(
    "mode,allowed",
    [
        ("unrestricted", True),
        ("explicit", True),
        ("short_subject", True),
        ("role", False),
        ("group", False),
        ("revoked", False),
        ("explicit_and_role", True),
    ],
)
def test_service_acl_requires_explicit_current_identity_or_unrestricted(client, uploaded, monkeypatch, mode, allowed):
    from runtime.api.agent_access import AgentAccess

    principal, row = uploaded

    async def verify():
        async with db.SessionLocal() as session:
            evidence, value = await read(session, row, principal)
            run = await session.get(db.Run, row["run_id"])
            access = AgentAccess(tenant_id=run.tenant_id, agent_id=run.agent_id, groups=[], roles=[], allowlist=[])
            if mode in {"role", "explicit_and_role"}:
                access.roles = ["tenant-admin"]
            if mode == "group":
                access.groups = ["users"]
            if mode in {"explicit", "explicit_and_role"}:
                access.allowlist = [principal.subject]
            if mode == "short_subject":
                access.allowlist = [principal.subject.removeprefix("human:")]
            if mode == "revoked":
                access.allowlist = ["human:other"]
            session.add(access)
            await session.commit()
            monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
            if allowed:
                await attachments.recheck_service(session, evidence, value, principal.tenant_id, principal.subject)
            else:
                with pytest.raises(HTTPException) as error:
                    await attachments.recheck_service(session, evidence, value, principal.tenant_id, principal.subject)
                assert error.value.status_code == 409

    client.portal.call(verify)
