"""Opt-in real Gateway/Policy ASGI fixture for section48, with no tool invocation.

Only disposable catalog/core bindings are fault-injected. Business saves and
compatibility reads must still use the actual Console/Runtime product endpoints.
"""
from __future__ import annotations

import secrets
import sqlite3
import time
from copy import deepcopy
from dataclasses import replace
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request


def install(console_app, provider, token_ttl_seconds: int, agent_id: str) -> dict:
    if not isinstance(agent_id, str) or not agent_id.startswith("section48-") or len(agent_id) > 64:
        raise ValueError("section48 fixed synthetic agent required")
    from capability_gateway import config, state
    from capability_gateway import main as gateway
    from capability_gateway.catalog import MemoryCatalog
    from capability_gateway.registry import SEED, Binding
    from runtime import gateway_client
    from runtime.config import settings

    if not config.keycloak_enabled():
        raise ValueError("section48 requires the signed Builder tools fixture first")
    originals = [cap.model_copy(update={"data_class": "public"}, deep=True) for cap in SEED
                 if cap.name in {"ticket.get", "ticket.search"}]
    if len(originals) != 2:
        raise ValueError("two exact synthetic read-only capabilities required")
    bindings = [Binding(agent_id=agent_id, capability_id=cap.id, kind="core") for cap in originals]
    # No '*' grants: deleting the owned binding must actually remove discovery.
    state.catalog = MemoryCatalog(originals, bindings, seed=False)
    config.TRUSTED_CALLERS = config.TRUSTED_CALLERS | frozenset({"ai-runtime-svc"})
    gateway_client.settings = replace(settings,
        gateway_token_url=settings.jwt_issuer + "/protocol/openid-connect/token",
        gateway_client_id="ai-runtime-svc")
    current = {"policy_unavailable": False, "faults": [], "gateway": [], "policy_requests": 0, "native_model_attempts": 0}
    from runtime.execution import local_generation
    from runtime.llm.client import LLMClient
    from runtime.rag import generation

    async def forbid_native(*args, **kwargs):
        current["native_model_attempts"] += 1
        raise RuntimeError("section48 no-model fixture rejects native generation")

    async def forbid_stream(*args, **kwargs):
        current["native_model_attempts"] += 1
        raise RuntimeError("section48 no-model fixture rejects native generation")
        if False:  # pragma: no cover - preserve async-generator interface
            yield None

    # Fixture-only rejection barriers, not generated answers or product adapters.
    LLMClient.chat = forbid_native
    LLMClient.stream_chat = forbid_stream
    local_generation.complete = forbid_native
    generation.complete = forbid_native

    actual_gateway = httpx.ASGITransport(app=gateway.app)
    actual_policy_sources = config.transport
    # Same loopback egress pass-through as the Builder tools fixture: real local
    # loopback servers (127.0.0.1/localhost/::1, any port) are reached through
    # the real httpx transport; the synthetic policy fault branch above and all
    # non-loopback Mock sources keep their original semantics.
    section48_loopback_transport = httpx.AsyncHTTPTransport()
    section48_loopback_hosts = frozenset({"127.0.0.1", "localhost", "::1"})

    class PolicySources(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if request.url.path == "/authz/check-batch":
                current["policy_requests"] += 1
                if current["policy_unavailable"]:
                    raise httpx.ConnectError("synthetic section48 policy outage", request=request)
                return await actual_policy_sources.handle_async_request(request)
            if request.url.host in section48_loopback_hosts:
                return await section48_loopback_transport.handle_async_request(request)
            return await actual_policy_sources.handle_async_request(request)

    class RuntimeGateway(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if (request.method, request.url.path) not in {("GET", "/capabilities"), ("POST", "/authz/check")}:
                current["gateway"].append({"method": request.method, "path": request.url.path,
                                           "status": 503, "blocked_non_observation": True})
                return httpx.Response(503, json={"detail": "section48 permits observation only"})
            response = await actual_gateway.handle_async_request(request)
            current["gateway"].append({"method": request.method, "path": request.url.path,
                                       "status": response.status_code})
            return response

    config.transport = PolicySources()
    gateway_client.set_transport_for_tests(RuntimeGateway())
    gateway_client._token = provider.token({
        "sub": "sa-section48-runtime", "azp": "ai-runtime-svc", "client_id": "ai-runtime-svc",
        "aud": "capability-gateway", "preferred_username": "service-account-section48-runtime",
        "exp": int(time.time()) + token_ttl_seconds,
    })
    gateway_client._token_expires_at = time.monotonic() + token_ttl_seconds - 30
    secret = secrets.token_hex(32)
    path, header = "/__fixture/section48/tools", "X-Section48-Owner"

    def guard(request):
        if not secrets.compare_digest(request.headers.get(header, ""), secret):
            raise HTTPException(403, "section48 fixture owner required")

    def report(action=None):
        from runtime.state import db as runtime_db

        database = runtime_db.engine.url.database
        if runtime_db.engine.url.get_backend_name() != "sqlite" or not database or database == ":memory:":
            raise HTTPException(503, "section48 independent SQLite observation unavailable")
        try:
            with sqlite3.connect("file:" + quote(database) + "?mode=ro", uri=True, timeout=1) as connection:
                run_count = connection.execute("SELECT count(*) FROM t_run WHERE agent_id=?", (agent_id,)).fetchone()[0]
                operation_count = connection.execute(
                    "SELECT count(*) FROM t_tool_operation WHERE run_id IN (SELECT run_id FROM t_run WHERE agent_id=?)",
                    (agent_id,),
                ).fetchone()[0]
        except sqlite3.Error:
            raise HTTPException(503, "section48 independent SQLite observation unavailable") from None
        return {"fixture_only": True, "agent_id": agent_id, "action": action,
                "catalog_source": "actual Gateway ASGI MemoryCatalog; no wildcard bindings",
                "policy_source": "actual baseline Policy ASGI with synthetic signed identities",
                "model_calls": 0, "creates_run": False, "invokes_tools": False,
                "runtime_runs_for_target": run_count, "tool_operations_for_target": operation_count,
                "native_model_attempts": current["native_model_attempts"],
                "gateway_invocation_attempts": sum(row["path"] == "/invoke" for row in current["gateway"]),
                "faults": list(current["faults"]), "gateway_reads": list(current["gateway"]),
                "policy_requests": current["policy_requests"]}

    async def fault(request: Request):
        guard(request)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(422, "section48 fixture fault body invalid") from None
        if type(body) is not dict or set(body) != {"action", "agent_id"}:
            raise HTTPException(422, "section48 fixture fault body invalid")
        if body["agent_id"] != agent_id:
            raise HTTPException(409, "section48 fixture target changed")
        action = body["action"]
        if action == "schema_bump":
            cap = next(item for item in originals if item.name == "ticket.get")
            schema = deepcopy(cap.input_schema)
            schema["x-section48-schema-generation"] = 2
            await state.catalog.upsert(cap.model_copy(update={"input_schema": schema}, deep=True))
        elif action == "revoke_binding":
            cap = next(item for item in originals if item.name == "ticket.get")
            if not await state.catalog.delete_binding(Binding(agent_id=agent_id, capability_id=cap.id, kind="core")):
                raise HTTPException(409, "section48 original core binding already absent")
        elif action == "policy_unavailable":
            current["policy_unavailable"] = True
        elif action == "reset":
            for cap in originals:
                await state.catalog.upsert(cap.model_copy(deep=True))
            for binding in bindings:
                await state.catalog.put_binding(binding)
            current["policy_unavailable"] = False
        else:
            raise HTTPException(422, "unknown section48 fixture action")
        current["faults"].append(action)
        return report(action)

    async def status(request: Request):
        guard(request)
        return report()

    console_app.add_api_route(path, fault, methods=["POST"])
    console_app.add_api_route(path, status, methods=["GET"])
    return {"enabled": True, "agent_id": agent_id, "fault_path": path,
            "fault_header": header, "fault_key": secret,
            "catalog_operator": {
                "user": "alice", "tenant": "default", "role": "ADMIN", "token_key": "alice",
                "binding": "catalog user token (tokens.json[token_key], sub=user/tenant=default) resolves at "
                           "Runtime /v1/workbench/identity to human:<user>/<tenant>, identical to the Console "
                           "operator required by console capability_catalog._identity",
                "probe_headers": "X-Console-User/X-Console-Role/X-Console-Tenant must equal user/role/tenant "
                                 "and X-AI-User-Token must carry tokens.json[token_key]",
            },
            "profile": "actual-gateway-asgi-baseline-policy-no-model",
            "fault_is_business_operation": False, "model_calls": 0}


def seed_console(console: str, info: dict) -> dict:
    """Create the fixed synthetic target as a real Console draft via the product API.

    Fixture initialization only: the saved draft is the Console-side target the
    section48 gateway bindings already point at, created through POST /agents with
    the catalog operator headers (the same operator/token pairing the admission
    Console check enforces). No publish, approval or quality step happens here.
    """
    operator = info["catalog_operator"]
    headers = {"X-Console-User": operator["user"], "X-Console-Role": operator["role"], "X-Console-Tenant": operator["tenant"]}
    agent_id = info["agent_id"]
    with httpx.Client(base_url=console, trust_env=False, timeout=10) as client:
        created = client.post("/agents", headers=headers, json={
            "agent_id": agent_id, "version": "1", "harness": "mock",
            "config": {"tools": ["ticket.get", "ticket.search"],
                       "quality_tools": {"policy": "local-readonly-tools-v1"}},
        })
        assert created.status_code == 201, created.text
        rows = client.get("/agents", headers=headers).json()
        row = next((item for item in rows if item.get("agent_id") == agent_id), None)
        assert row is not None and row["version"] == "1" and row["status"] == "draft", row
    return {"console_seed": {"created_via": "POST /agents (product Console API)",
                             "operator": operator["user"], "tenant": operator["tenant"],
                             "version": "1", "tools": ["ticket.get", "ticket.search"],
                             "quality_tools": {"policy": "local-readonly-tools-v1"},
                             "status": row["status"], "revision": row["revision"],
                             "visible_to_operator": True}}
