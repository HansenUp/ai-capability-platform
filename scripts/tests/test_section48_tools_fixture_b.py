"""Real Gateway/Policy ASGI fixture isolation; child process, no servers/native."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

RUNNER = r"""
import asyncio
import json
from pathlib import Path

import httpx
from fastapi import FastAPI
from sqlalchemy import func, select
from test_auth import IdP

from runtime.api import auth
from runtime.api.builder_tool_compatibility import router
from runtime.state import db
import builder_tools_browser_fixture
import section48_tools_browser_fixture

async def main():
    provider = IdP()
    auth.set_transport_for_tests(provider.transport())
    builder_tools_browser_fixture.install(provider, 600)
    owner_app = FastAPI()
    agent = "section48-isolated-target"
    owner = section48_tools_browser_fixture.install(owner_app, provider, 600, agent)
    assert owner["profile"] == "actual-gateway-asgi-baseline-policy-no-model"
    runtime_app = FastAPI()
    runtime_app.include_router(router)
    async with db.engine.begin() as connection:
        await connection.run_sync(db.Base.metadata.create_all)
    async def run_count():
        async with db.SessionLocal() as session:
            return await session.scalar(select(func.count()).select_from(db.Run))
    assert await run_count() == 0
    snapshot = {"profile": "bounded-local-text-v1", "agent_id": agent, "version": "1",
                "payload": {"system_prompt": "Public isolated fixture only", "model_alias": "default-chat",
                            "harness": "mock", "config": {"tools": ["ticket.get"]}}}
    credential = provider.token({"sub": "alice", "tenant": "default"})
    headers = {"Authorization": "Bearer " + credential}
    owner_headers = {owner["fault_header"]: owner["fault_key"]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=runtime_app), base_url="http://runtime.test") as runtime, \
               httpx.AsyncClient(transport=httpx.ASGITransport(app=owner_app), base_url="http://console.test") as control:
        async def observe(body=None):
            return await runtime.post("/v1/builder/tool-compatibility", headers=headers, json=body or snapshot)
        async def fault(action):
            response = await control.post(owner["fault_path"], headers=owner_headers, json={"action": action, "agent_id": agent})
            assert response.status_code == 200, response.status_code
            return response.json()
        assert (await control.post(owner["fault_path"], headers={owner["fault_header"]: "wrong-owner"},
            json={"action": "reset", "agent_id": agent})).status_code == 403
        assert (await control.post(owner["fault_path"], headers=owner_headers,
            json={"action": "reset", "agent_id": "section48-other-target"})).status_code == 409
        positive = await observe()
        assert positive.status_code == 200, positive.status_code
        value = positive.json()
        assert value["current_authorization"]["status"] == "verified_current_read"
        assert value["configuration_support"]["status"] == "unsupported"
        assert value["executes_actions"] is False and value["quality_eligible"] is False
        assert positive.headers["Cache-Control"] == "no-store"
        assert credential not in positive.text and owner["fault_key"] not in positive.text
        await fault("schema_bump")
        stale = await observe({**snapshot, "expected_catalog_digest": value["catalog_digest"]})
        assert stale.status_code == 409, stale.status_code
        current = await observe()
        assert current.status_code == 200 and current.json()["catalog_digest"] != value["catalog_digest"]
        await fault("reset")
        assert (await observe()).json()["catalog_digest"] == value["catalog_digest"]
        await fault("revoke_binding")
        revoked = await observe()
        assert revoked.status_code == 403, revoked.status_code
        await fault("reset")
        await fault("policy_unavailable")
        unavailable = await observe()
        assert unavailable.status_code == 502, unavailable.status_code
        invalid = await runtime.post("/v1/builder/tool-compatibility", headers={"Authorization": "Bearer invalid"}, json=snapshot)
        assert invalid.status_code == 401
        report = (await control.get(owner["fault_path"], headers=owner_headers)).json()
        assert report["policy_requests"] > 0
        for key in ("runtime_runs_for_target", "tool_operations_for_target", "native_model_attempts", "gateway_invocation_attempts"):
            assert type(report[key]) is int and report[key] == 0
        assert report["model_calls"] == 0 and report["creates_run"] is False and report["invokes_tools"] is False
        assert all((row["method"], row["path"]) in {("GET", "/capabilities"), ("POST", "/authz/check")}
                   for row in report["gateway_reads"])
        assert not any(row.get("blocked_non_observation") for row in report["gateway_reads"])
        assert await run_count() == 0
        print(json.dumps({"positive": positive.status_code, "schema_stale": stale.status_code,
            "revoked_binding": revoked.status_code, "policy_unavailable": unavailable.status_code,
            "wrong_owner": 403, "wrong_target": 409, "invalid_jwt": invalid.status_code,
            "gateway_observations": len(report["gateway_reads"]), "actual_policy_requests": report["policy_requests"],
            "run_count": 0, "invoke_count": 0, "native_calls": 0,
            "owner_runtime_runs": report["runtime_runs_for_target"], "owner_tool_operations": report["tool_operations_for_target"],
            "owner_native_attempts": report["native_model_attempts"], "owner_gateway_invocations": report["gateway_invocation_attempts"],
            "scope": "real application ASGI/signed identities/in-memory catalog/explicit baseline; no product business or network server"}))
    await db.engine.dispose()

asyncio.run(main())
"""


def test_actual_signed_gateway_catalog_policy_and_owner_faults_are_isolated(tmp_path):
    sources = [
        "scripts",
        "services/runtime/src",
        "services/runtime/tests",
        "services/console-api/src",
        "services/capability-gateway/src",
        "services/policy/src",
        "packages/contract/src",
    ]
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "LANG") if key in os.environ}
    env.update(
        PYTHONPATH=os.pathsep.join(str(ROOT / item) for item in sources),
        DATABASE_URL="sqlite+aiosqlite:///" + str(tmp_path / "runtime.db"),
        WORKSPACE_DIR=str(tmp_path / "workspace"),
        AUTH_REQUIRED="true",
        JWT_ISSUER="http://idp.test/realms/ai-platform",
        JWT_AUDIENCE="ai-runtime",
        JWKS_URL="http://idp.test/realms/ai-platform/protocol/openid-connect/certs",
        POLICY_ENGINE="baseline",
        EGRESS_ALLOWLIST="http://idp.test",
        RUNTIME_ENV="dev",
    )
    result = subprocess.run(  # noqa: S603 - fixed trusted inline test source, isolated environment
        [sys.executable, "-c", RUNNER], cwd=ROOT, env=env, capture_output=True, text=True, timeout=90
    )
    # Only controlled constant failures/statuses and the final safe report leave
    # the child. Its in-memory signed tokens and owner key are never serialized.
    if result.returncode:
        tail = re.sub(r"[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", "[redacted-jwt]", result.stderr[-2500:])
        tail = re.sub(r"[a-f0-9]{64}", "[redacted-long-hex]", tail)
        pytest.fail("isolated real-Gateway child failed; sanitized tail: " + tail)
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert report["positive"] == 200 and report["schema_stale"] == 409
    assert report["revoked_binding"] == 403 and report["policy_unavailable"] == 502
    assert report["run_count"] == report["invoke_count"] == report["native_calls"] == 0
    (tmp_path / "safe-result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
