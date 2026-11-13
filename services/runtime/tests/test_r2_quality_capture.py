"""Bounded source provenance, private consent, redaction and idempotent capture."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from runtime.api import quality_capture as capture
from runtime.api.auth import Principal, current_principal
from runtime.quality import common
from runtime.run.invariant import message_hash
from runtime.state import db

OWNER = Principal(subject="human:capture-owner", tenant_id="capture-test", auth_method="user", token="local-test-token")  # noqa: S106 -- synthetic fixture


@pytest.fixture
async def context(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/capture.db")
    async with engine.begin() as conn:
        await conn.run_sync(db.Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "SessionLocal", sessions)
    app = FastAPI()
    app.include_router(capture.router)
    app.dependency_overrides[current_principal] = lambda: OWNER
    async with sessions() as session:
        agent = db.AgentVersion(
            agent_id="capture-agent",
            version="1",
            tenant_id=OWNER.tenant_id,
            harness="mock",
            model_alias="mock",
            system_prompt="synthetic",
            config={},
            revision=1,
        )
        session.add(agent)
        await session.flush()
        messages = [{"role": "user", "content": "Contact person@example.com"}]
        session.add(
            db.Run(
                run_id="run_capture",
                tenant_id=OWNER.tenant_id,
                subject=OWNER.subject,
                agent_id=agent.agent_id,
                agent_version="1",
                model_alias="mock",
                state="completed",
                last_seq=3,
            )
        )
        session.add(db.RunInput(run_id="run_capture", messages=messages, fingerprint=message_hash(messages)))
        session.add_all(
            [
                db.RunEventRow(
                    run_id="run_capture",
                    seq=1,
                    type="run.created",
                    payload={
                        "quality_source": common.source_binding(agent),
                        "agent_id": agent.agent_id,
                        "agent_version": "1",
                        "subject": OWNER.subject,
                        "model_alias": "mock",
                        "initial_messages_hash": message_hash(messages),
                    },
                ),
                db.RunEventRow(run_id="run_capture", seq=2, type="model.response", payload={"text": "Contact person@example.com"}),
                db.RunEventRow(run_id="run_capture", seq=3, type="run.state_changed", payload={"to": "completed"}),
            ]
        )
        await session.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://capture.test") as client:
        yield client, sessions, app
    await engine.dispose()


def preview_body(**extra):
    return {"run_id": "run_capture", "fields": ["input", "output"], "expected_last_seq": 3} | extra


async def test_preview_does_not_persist_and_confirm_is_idempotent(context):
    client, sessions, _ = context
    preview = await client.post("/v1/quality/captures/preview", json=preview_body())
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert "person@example.com" not in preview.text
    assert body["input"] == "Contact [REDACTED:email]"
    assert preview.headers["cache-control"] == "no-store"
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(capture.QualityCapture)) == 0
    command = preview_body(request_id=str(uuid4()), consent=True, preview_digest=body["preview_digest"])
    first = await client.post("/v1/quality/captures", json=command)
    assert first.status_code == 200, first.text
    retry = await client.post("/v1/quality/captures", json=command)
    assert retry.json() == first.json()
    async with sessions() as session:
        row = await session.scalar(select(capture.QualityCapture))
        assert row.input == "Contact [REDACTED:email]"
        assert "person@example.com" not in str((await session.scalars(select(db.Audit))).all())
        assert await session.scalar(select(func.count()).select_from(capture.QualityCapture)) == 1
        assert await session.scalar(select(func.count()).select_from(db.Audit)) == 1
        await session.delete(await session.get(db.RunInput, "run_capture"))
        await session.commit()
    # A known confirmed receipt does not regenerate data from subsequently missing inputs.
    assert (await client.post("/v1/quality/captures", json=command)).json() == first.json()
    command["fields"] = ["input"]
    assert (await client.post("/v1/quality/captures", json=command)).status_code == 409


@pytest.mark.parametrize("change", ["other_subject", "other_tenant", "app_token", "no_token"])
async def test_identity_and_ownership(context, change):
    client, _, app = context
    from dataclasses import replace

    actor = {
        "other_subject": replace(OWNER, subject="human:other"),
        "other_tenant": replace(OWNER, tenant_id="other"),
        "app_token": replace(OWNER, auth_method="client_credentials"),
        "no_token": replace(OWNER, token=None),
    }[change]
    app.dependency_overrides[current_principal] = lambda: actor
    response = await client.post("/v1/quality/captures/preview", json=preview_body())
    assert response.status_code == (404 if change.startswith("other") else 403)
    assert response.headers["cache-control"] == "no-store"
    assert "person@example.com" not in response.text


@pytest.mark.parametrize(
    "change",
    [
        "missing_input",
        "input_tamper",
        "missing_provenance",
        "event_gap",
        "attachment",
        "tool",
        "internal",
        "changed_config",
        "not_completed",
        "secret",
    ],
)
async def test_unverifiable_or_sensitive_sources_refused(context, change):
    client, sessions, _ = context
    async with sessions() as session:
        run = await session.get(db.Run, "run_capture")
        created = await session.get(db.RunEventRow, ("run_capture", 1))
        source_input = await session.get(db.RunInput, "run_capture")
        if change == "missing_input":
            await session.delete(source_input)
        elif change == "input_tamper":
            source_input.messages = [{"role": "user", "content": "tampered"}]
        elif change == "missing_provenance":
            created.payload = {"initial_messages_hash": source_input.fingerprint}
        elif change == "event_gap":
            await session.delete(await session.get(db.RunEventRow, ("run_capture", 2)))
        elif change == "attachment":
            created.payload = created.payload | {"attachments": [{"artifact_id": "private"}]}
        elif change == "tool":
            (await session.get(db.RunEventRow, ("run_capture", 2))).type = "tool.result"
        elif change == "internal":
            (await session.get(db.RunEventRow, ("run_capture", 2))).payload = {"text": "private", "data_class": "internal"}
        elif change == "changed_config":
            (await session.scalar(select(db.AgentVersion))).config = {"data_class": "public"}
        elif change == "not_completed":
            run.state = "working"
        elif change == "secret":
            (await session.get(db.RunEventRow, ("run_capture", 2))).payload = {"text": "password=private-value"}
        await session.commit()
    response = await client.post("/v1/quality/captures/preview", json=preview_body())
    assert response.status_code == 409, response.text
    assert "person@example.com" not in response.text and "private-value" not in response.text


async def test_preview_binding_consent_and_private_errors(context):
    client, sessions, _ = context
    result = (await client.post("/v1/quality/captures/preview", json=preview_body())).json()
    command = preview_body(request_id=str(uuid4()), consent=True, preview_digest=result["preview_digest"])
    command["preview_digest"] = "0" * 64
    assert (await client.post("/v1/quality/captures", json=command)).status_code == 409
    command["preview_digest"] = result["preview_digest"]
    command["fields"] = ["input"]
    assert (await client.post("/v1/quality/captures", json=command)).status_code == 409
    command["consent"] = 1
    command["private"] = "original-secret-text"
    bad = await client.post("/v1/quality/captures", json=command)
    assert bad.status_code == 422 and "original-secret-text" not in bad.text
    assert bad.headers["cache-control"] == "no-store"
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(capture.QualityCapture)) == 0


async def test_current_authorization_rechecked_for_confirm_and_retry(context, monkeypatch):
    client, _, _ = context
    from runtime.api import agent_access

    result = (await client.post("/v1/quality/captures/preview", json=preview_body())).json()
    command = preview_body(request_id=str(uuid4()), consent=True, preview_digest=result["preview_digest"])
    assert (await client.post("/v1/quality/captures", json=command)).status_code == 200

    async def denied(*args):
        return False

    monkeypatch.setattr(agent_access, "allowed", denied)
    assert (await client.post("/v1/quality/captures", json=command)).status_code == 404
    command["request_id"] = str(uuid4())
    assert (await client.post("/v1/quality/captures", json=command)).status_code == 404


def test_formal_migration_and_router_are_mounted(client):
    """The normal Runtime lifespan creates the capture table via migrations."""
    import asyncio

    from sqlalchemy import inspect

    async def tables():
        async with db.engine.connect() as connection:
            return await connection.run_sync(lambda conn: inspect(conn).get_table_names())

    assert "t_quality_capture" in asyncio.run(tables())
    response = client.post("/v1/quality/captures/preview", json=preview_body())
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"


async def test_readonly_receipt_recovery_is_private_and_reauthorized(context, monkeypatch):
    from dataclasses import replace

    from runtime.api import agent_access

    client, sessions, app = context
    result = (await client.post("/v1/quality/captures/preview", json=preview_body())).json()
    command = preview_body(request_id=str(uuid4()), consent=True, preview_digest=result["preview_digest"])
    confirmed = await client.post("/v1/quality/captures", json=command)
    path = "/v1/quality/captures/by-request/" + command["request_id"]
    recovered = await client.get(path)
    assert recovered.status_code == 200 and recovered.json() == confirmed.json()
    assert recovered.headers["cache-control"] == "no-store"
    assert (await client.get("/v1/quality/captures/by-request/" + str(uuid4()))).status_code == 404
    for actor in [replace(OWNER, subject="human:other"), replace(OWNER, tenant_id="other")]:
        app.dependency_overrides[current_principal] = lambda: actor  # noqa: B023 -- each request awaited before next identity
        assert (await client.get(path)).status_code == 404
    app.dependency_overrides[current_principal] = lambda: OWNER

    async def denied(*args):
        return False

    monkeypatch.setattr(agent_access, "allowed", denied)
    assert (await client.get(path)).status_code == 404
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(capture.QualityCapture)) == 1
        assert await session.scalar(select(func.count()).select_from(db.Audit)) == 1


async def test_concurrent_confirm_uses_one_immutable_record(context):
    import asyncio

    client, sessions, _ = context
    result = (await client.post("/v1/quality/captures/preview", json=preview_body())).json()
    command = preview_body(request_id=str(uuid4()), consent=True, preview_digest=result["preview_digest"])
    responses = await asyncio.gather(*(client.post("/v1/quality/captures", json=command) for _ in range(3)))
    assert all(response.status_code == 200 for response in responses)
    assert len({response.json()["capture_id"] for response in responses}) == 1
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(capture.QualityCapture)) == 1
        assert await session.scalar(select(func.count()).select_from(db.Audit)) == 1


async def test_opt_in_request_binding_is_original_and_legacy_shape_unchanged(context):
    client, sessions, _ = context
    preview = (await client.post("/v1/quality/captures/preview", json=preview_body())).json()
    command = preview_body(request_id=str(uuid4()), consent=True, preview_digest=preview["preview_digest"])
    plain = await client.post("/v1/quality/captures", json=command)
    assert plain.status_code == 200 and "request_binding" not in plain.json()
    path = "/v1/quality/captures/by-request/" + command["request_id"]
    recovered = await client.get(path + "?include_request_binding=true")
    assert recovered.status_code == 200, recovered.text
    proof = recovered.json().pop("request_binding")
    assert proof == {
        "protocol": "quality-capture-request-binding-v1",
        "request_id": command["request_id"], "request_digest": common.digest(command),
        "tenant_id": OWNER.tenant_id, "subject": OWNER.subject,
        "agent_id": "capture-agent", "agent_version": "1", "source_run_id": "run_capture",
        "source_last_seq": 3, "fields": ["input", "output"],
    }
    assert (await client.get(path)).json() == plain.json()
    assert (await client.post("/v1/quality/captures?include_request_binding=true", json=command)).json() == recovered.json()
    async with sessions() as session:
        row = await session.scalar(select(capture.QualityCapture))
        assert row.request_metadata == command
        assert "request_metadata" not in row.source_binding and "request_binding" not in row.source_binding
        row.request_metadata = None  # Historical rows are not backfilled with guessed facts.
        await session.commit()
    assert (await client.get(path)).json() == plain.json()
    assert (await client.get(path + "?include_request_binding=true")).status_code == 409
    assert (await client.post("/v1/quality/captures?include_request_binding=true", json=command)).status_code == 409


@pytest.mark.parametrize("change", ["metadata", "digest", "source_seq", "source_owner", "source_state", "source_agent"])
async def test_opt_in_request_binding_rejects_changed_original_facts(context, change):
    client, sessions, _ = context
    preview = (await client.post("/v1/quality/captures/preview", json=preview_body())).json()
    command = preview_body(request_id=str(uuid4()), consent=True, preview_digest=preview["preview_digest"])
    result = await client.post("/v1/quality/captures?include_request_binding=true", json=command)
    assert result.status_code == 200 and result.json()["request_binding"]["source_last_seq"] == 3
    async with sessions() as session:
        row = await session.scalar(select(capture.QualityCapture))
        run = await session.get(db.Run, "run_capture")
        if change == "metadata":
            row.request_metadata = row.request_metadata | {"expected_last_seq": 4}
        elif change == "digest":
            row.request_digest = "0" * 64
        elif change == "source_seq":
            run.last_seq = 4
        elif change == "source_owner":
            run.subject = "human:other"
        elif change == "source_state":
            run.state = "failed"
        else:
            run.agent_id = "another-agent"
        await session.commit()
    recovered = await client.get("/v1/quality/captures/by-request/" + command["request_id"] + "?include_request_binding=true")
    assert recovered.status_code == 409, recovered.text
    assert recovered.headers["cache-control"] == "no-store"
    assert "request_binding" not in recovered.json()
