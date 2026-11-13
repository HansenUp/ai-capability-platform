"""HTTP and owned subprocess substitutes; no Docker or live identity calls."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from console_api import recovery_drills as drills
from console_api.db import SessionLocal


@pytest.fixture
def local(c, monkeypatch):
    monkeypatch.setenv("CONSOLE_LOCAL_RECOVERY_DRILL", "1")
    monkeypatch.setenv("CONSOLE_ENV", "dev")
    monkeypatch.setattr(drills, "_stopping", False)
    calls = []

    async def identity(token, op):
        if token != "human-proof" or op.user != "tester":  # noqa: S105 - synthetic token
            raise HTTPException(403, "binding failed")
        return "human:tester"

    async def transport(request):
        calls.append(request)
        return httpx.Response(200, json={"private": "not exposed"})

    monkeypatch.setattr(drills, "_identity", identity)
    monkeypatch.setattr(drills, "_runtime_base", lambda: "http://127.0.0.1:8000")
    monkeypatch.setattr(drills, "_transport", httpx.MockTransport(transport))
    app = FastAPI()
    app.include_router(drills.router)
    with TestClient(app) as client:
        yield (
            client,
            {
                "Authorization": "Bearer human-proof",
                "X-Console-User": "tester",
                "X-Console-Tenant": uuid4().hex,
                "X-Console-Role": "TENANT_ADMIN",
            },
            calls,
        )


def test_permission_gates_and_user_token_not_service_token(local, monkeypatch):
    client, headers, calls = local
    value = client.get("/recovery-drills/identity", headers=headers)
    assert value.status_code == 200 and "private" not in value.text
    assert calls[-1].url.path == "/admin/nodes"
    assert calls[-1].headers["authorization"] == "Bearer human-proof"
    assert client.get("/recovery-drills", headers=headers | {"X-Console-Role": "ADMIN"}).status_code == 403
    assert client.get("/recovery-drills", headers=headers | {"X-Console-User": "other"}).status_code == 403
    monkeypatch.delenv("CONSOLE_LOCAL_RECOVERY_DRILL")
    assert client.get("/recovery-drills", headers=headers).status_code == 503


def test_post_once_scope_and_unknown_recovery(local, monkeypatch):
    client, headers, _ = local
    runs = []

    async def fake_run(drill_id):
        runs.append(drill_id)

    monkeypatch.setattr(drills, "_run", fake_run)
    identifier = str(uuid4())
    body = {"drill_id": identifier, "confirm": True}
    response = client.post("/recovery-drills", headers=headers, json=body)
    assert response.status_code == 202
    assert client.post("/recovery-drills", headers=headers, json=body).status_code == 202
    assert runs == [identifier]
    assert client.post("/recovery-drills", headers=headers, json=body | {"drill_id": str(uuid4())}).status_code == 409
    foreign = headers | {"X-Console-Tenant": "foreign"}
    assert client.get("/recovery-drills/" + identifier, headers=foreign).status_code == 404
    assert client.get("/recovery-drills", headers=foreign).json() == {"items": []}
    assert client.post("/recovery-drills", headers=headers, json=body | {"command": "anything"}).status_code == 422
    client.portal.call(drills.start)
    assert client.get("/recovery-drills/" + identifier, headers=headers).json()["status"] == "FAILED_UNKNOWN"
    assert runs == [identifier]
    assert client.post("/recovery-drills", headers=headers, json=body | {"drill_id": str(uuid4())}).status_code == 409

    # Tests only: release the deliberately unknown row without restarting any process.
    async def release():
        async with SessionLocal() as session:
            row = await session.get(drills.RecoveryDrill, identifier)
            row.active_slot = None
            await session.commit()

    client.portal.call(release)


def test_fixed_owned_subprocess_result_projection_and_shutdown(local, monkeypatch):
    client, headers, _ = local
    started = []
    cleanup = {"worker_pids_exited": True, "owned_container_removed": True, "token_removed": True}

    class Process:
        returncode = None
        terminated = False

        async def wait(self):
            await asyncio.sleep(0)
            self.returncode = 0
            return 0

        def terminate(self):
            self.terminated = True

    async def spawn(*args, **kwargs):
        started.append(args)
        output = Path(args[-1])
        assert output.parent.stat().st_mode & 0o777 == 0o700
        output.write_text(  # noqa: ASYNC240 - tiny subprocess fixture
            json.dumps(
                {
                    "passed": True,
                    "scope": "local-synthetic",
                    "cleanup": cleanup,
                    "recovery_seconds": 3.2,
                    "workspace": "secret",
                    "token": "secret",
                }
            )
        )
        return Process()

    monkeypatch.setattr(drills.asyncio, "create_subprocess_exec", spawn)
    identifier = str(uuid4())

    async def run():
        async with SessionLocal() as session:
            session.add(
                drills.RecoveryDrill(
                    drill_id=identifier, tenant_id=headers["X-Console-Tenant"], owner="tester", status="RUNNING", active_slot="active"
                )
            )
            await session.commit()
        await drills._run(identifier)

    client.portal.call(run)
    result = client.get("/recovery-drills/" + identifier, headers=headers).json()
    assert result["status"] == "COMPLETED" and result["result"]["recovery_seconds"] == 3.2
    assert "secret" not in json.dumps(result)
    assert started[0][:3] == (
        str(drills.ROOT / ".venv/bin/python"),
        str(drills.ROOT / "scripts/verify_r2_isolated_recovery.py"),
        "--output",
    )
    process = Process()
    drills._processes.add(process)
    try:
        client.portal.call(drills.stop)
        assert process.terminated
    finally:
        drills._processes.discard(process)


def test_runtime_admin_and_delegated_identity_rejected(local, monkeypatch):
    client, headers, _ = local

    async def delegated(request):
        return httpx.Response(200, json={"actor": "app:delegated"})

    monkeypatch.setattr(drills, "_transport", httpx.MockTransport(delegated))
    assert client.get("/recovery-drills/identity", headers=headers).status_code == 403

    async def denied(request):
        return httpx.Response(403) if request.url.path == "/admin/nodes" else httpx.Response(200, json={"actor": None})

    monkeypatch.setattr(drills, "_transport", httpx.MockTransport(denied))
    assert client.get("/recovery-drills/identity", headers=headers).status_code == 403


@pytest.mark.parametrize("change", [{"confirm": False}, {"confirm": 1}, {"path": "/not-accepted/output"}, {"drill_id": "not-a-uuid"}])
def test_only_explicit_uuid_confirmation_payload(local, change):
    client, headers, _ = local
    body = {"drill_id": str(uuid4()), "confirm": True} | change
    assert client.post("/recovery-drills", headers=headers, json=body).status_code == 422


def test_missing_result_is_unknown_and_not_replayed(local, monkeypatch):
    client, headers, _ = local
    calls = []

    class FailedProcess:
        returncode = 1

        async def wait(self):
            return 1

    async def spawn(*args, **kwargs):
        calls.append(args)
        return FailedProcess()

    monkeypatch.setattr(drills.asyncio, "create_subprocess_exec", spawn)
    identifier = str(uuid4())
    body = {"drill_id": identifier, "confirm": True}
    assert client.post("/recovery-drills", headers=headers, json=body).status_code == 202

    async def finish():
        if drills._tasks:
            await asyncio.gather(*tuple(drills._tasks))

    client.portal.call(finish)
    assert client.get("/recovery-drills/" + identifier, headers=headers).json()["status"] == "FAILED_UNKNOWN"
    assert client.post("/recovery-drills", headers=headers, json=body).status_code == 202
    assert len(calls) == 1

    async def release():
        async with SessionLocal() as session:
            row = await session.get(drills.RecoveryDrill, identifier)
            row.active_slot = None
            await session.commit()

    client.portal.call(release)
