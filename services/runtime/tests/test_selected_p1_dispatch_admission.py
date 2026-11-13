"""P1-A dispatch admission (frozen C-SEL-11/C-SEL-12).

Formal Run dispatch (``workbench_create.apply`` → ``runner.persist_run``) and each
quality-regression child Run dispatch (``quality_regressions.execute``) must pass a
fresh selected catalog+PDP admission first. A rejection carries a stable reason
code and creates no Run, RunEvent, ToolOperation or model dispatch. The formal
policy is safe by default and independent of ``RUNTIME_SELECTED_ADMISSION``.
"""

from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth
from runtime.api import quality_regressions as quality_api
from runtime.api.auth import current_principal
from runtime.execution import builder_tool_compatibility_v1 as compat
from runtime.execution import selected_admission_v1 as admission
from runtime.loop import runner
from runtime.quality import common, datasets, regression
from runtime.quality import tool_evidence as tool_quality
from runtime.state import db

TENANT = "default"


def _spec(name, *, drift=False):
    return {
        "name": name,
        "description": "read-only synthetic",
        "input_schema": {"type": "object", "properties": {"id": {"type": "integer" if drift else "string"}}},
        "capability_id": "cap." + name,
        "risk_level": "read",
        "data_class": "public",
        "tenant": TENANT,
        "system": "synthetic",
    }


@pytest.fixture
def gateway(monkeypatch):
    """Fresh catalog+PDP source: ``allow`` by default, revocable per test."""
    state = {"decision": "allow", "missing": False, "drift": False, "deny_after": None, "calls": 0, "catalog_calls": 0}

    async def request(method, path, *, user_token, **kwargs):
        state["calls"] += 1
        if path == "/capabilities":
            state["catalog_calls"] += 1
            params = kwargs.get("params") or {}
            names = (params.get("names") or "ticket.get").split(",")
            # C批C2：第 1 次目录读是 admitted scope 派生；漂移注入在双读的第 1 次校验读上。
            drift = state["drift"] and state["catalog_calls"] == 3
            specs = [] if state["missing"] else [_spec(name, drift=drift) for name in names]
            return httpx.Response(
                200,
                request=httpx.Request(method, "http://gw.test" + path),
                json={"subject": params.get("subject"), "agent": params.get("agent"), "tools": specs},
            )
        assert path == "/authz/check", path
        decision = state["decision"]
        if state["deny_after"] is not None and state["calls"] > state["deny_after"]:
            decision = "deny"
        return httpx.Response(200, request=httpx.Request(method, "http://gw.test" + path), json={"decision": decision, "reason": None})

    monkeypatch.setattr(compat.gateway_client, "request", request)
    return state


@pytest.fixture
def authn(monkeypatch):
    provider = IdP()
    monkeypatch.setattr(
        auth, "settings", replace(auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE)
    )
    auth.set_transport_for_tests(provider.transport())
    yield provider, monkeypatch
    auth.set_transport_for_tests(None)


def publish(client, provider, config):
    """Publish a selected-tool AgentVersion through the real admin API."""
    agent = "p1a-" + uuid4().hex[:10]
    admin = bearer(provider.token({"sub": "u-p1a-admin", "tenant": TENANT, "realm_access": {"roles": ["platform-admin"]}}))
    body = {"agent_id": agent, "version": "1", "system_prompt": "synthetic selected", "config": config}
    assert client.post("/admin/agents", json=body, headers=admin).status_code == 201
    assert client.post(f"/admin/agents/{agent}/versions/1/publish", json={"eval_passed": True}, headers=admin).status_code == 200
    return agent


@pytest.fixture
def formal_env(client, gateway, authn):
    provider, monkeypatch = authn
    # Unique subject per test: the workbench scope (and its active attempt) is
    # keyed by owner, so tests must not share one.
    owner = bearer(provider.token({"sub": "u-p1a-" + uuid4().hex[:8], "tenant": TENANT}))
    agent = publish(client, provider, {"tools": ["ticket.get"], "data_class": "public"})
    return client, owner, agent, gateway, monkeypatch


def _prepare(client, owner, agent, attempt_id, text="synthetic selected create"):
    return client.post(
        "/v1/workbench/create-attempts",
        headers=owner,
        json={"attempt_id": attempt_id, "agent_id": agent, "text": text},
    )


async def _counts(agent):
    async with db.SessionLocal() as session:
        row = await session.scalar(
            select(db.AgentVersion).where(db.AgentVersion.tenant_id == TENANT, db.AgentVersion.agent_id == agent)
        )
        return {
            "runs": await session.scalar(select(func.count()).select_from(db.Run).where(db.Run.agent_id == agent)),
            "events": await session.scalar(
                select(func.count())
                .select_from(db.RunEventRow)
                .join(db.Run, db.Run.run_id == db.RunEventRow.run_id)
                .where(db.Run.agent_id == agent)
            ),
            "operations": await session.scalar(
                select(func.count())
                .select_from(db.ToolOperation)
                .join(db.Run, db.Run.run_id == db.ToolOperation.run_id)
                .where(db.Run.agent_id == agent)
            ),
            "attempts": await session.scalar(
                select(func.count()).select_from(db.WorkbenchAttempt).where(db.WorkbenchAttempt.create_agent == agent)
            ),
            "agent": (row.system_prompt, row.model_alias, row.harness, row.config, row.revision),
        }


@pytest.mark.parametrize("flag", [None, "0", "1"])
def test_formal_run_revoked_is_rejected_without_side_effects(formal_env, flag):
    client, owner, agent, gateway, monkeypatch = formal_env
    if flag is None:
        monkeypatch.delenv(admission.ENFORCEMENT_FLAG, raising=False)
    else:
        monkeypatch.setenv(admission.ENFORCEMENT_FLAG, flag)
    # Safe default: formal dispatch never consults the draft-profile flag.
    assert admission.FORMAL_DISPATCH_ENFORCED is True

    before = client.portal.call(_counts, agent)
    dispatched = []
    original = runner.drive

    def counting(*args, **kwargs):
        dispatched.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(runner, "drive", counting)
    gateway["decision"] = "deny"
    attempt_id = str(uuid4())
    rejected = _prepare(client, owner, agent, attempt_id)
    assert rejected.status_code == 403, rejected.text
    assert rejected.json()["code"] == "REVOKED"
    assert rejected.json()["detail"].startswith("REVOKED: ")
    assert client.portal.call(_counts, agent) == before
    assert dispatched == []
    assert client.get("/v1/workbench/attempts", headers=owner).json()["active"] is None

    # No attempt was consumed: the same attempt id is retryable once authorized.
    gateway["decision"] = "allow"
    retried = _prepare(client, owner, agent, attempt_id)
    assert retried.status_code == 200 and retried.json()["status"] == "PREPARED"


def test_formal_run_catalog_unavailable_is_403_and_drift_is_409(formal_env):
    client, owner, agent, gateway, _ = formal_env
    gateway["missing"] = True
    unavailable = _prepare(client, owner, agent, str(uuid4()))
    # C批C2：目录可读但不含该工具 → UNSUPPORTED_TOOL（准入面判定；语义自本批迁移，
    # 原首版白名单外的“目录缺失”误标 UNAVAILABLE）。不可达仍是 502 UNAVAILABLE。
    assert unavailable.status_code == 403 and unavailable.json()["code"] == "UNSUPPORTED_TOOL"
    gateway["missing"] = False
    gateway["drift"] = True
    stale = _prepare(client, owner, agent, str(uuid4()))
    assert stale.status_code == 409 and stale.json()["code"] == "SCHEMA_STALE"
    assert client.portal.call(_counts, agent)["runs"] == 0


def test_formal_run_admitted_creates_bound_run(formal_env):
    client, owner, agent, gateway, _ = formal_env
    text = "synthetic selected admitted create"
    prepared = _prepare(client, owner, agent, str(uuid4()), text)
    assert prepared.status_code == 200, prepared.text
    row = prepared.json()
    assert row["status"] == "PREPARED"
    executed = client.post(
        f"/v1/workbench/attempts/{row['attempt_id']}/execute",
        headers=owner,
        json={"fingerprint": row["fingerprint"], "revision": row["revision"], "value": text},
    )
    assert executed.status_code == 200, executed.text
    assert executed.json()["status"] == "COMMITTED"

    async def check():
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, row["run_id"])
            assert run is not None and run.agent_id == agent and run.agent_version == "1"
            created = await session.get(db.RunEventRow, (row["run_id"], 1))
            assert created.type == "run.created"
            assert created.payload["agent_id"] == agent and created.payload["agent_version"] == "1"

    client.portal.call(check)


# ---- quality regression child Run dispatch ----


async def _seed_regression(agent_config):
    agent_id = "p1a-q-" + uuid4().hex[:10]
    case = {
        "case_id": str(uuid4()),
        "capture_id": str(uuid4()),
        "capture_digest": "a" * 64,
        "source_digest": "b" * 64,
        "redaction_policy_version": "public-text-pii-v1",
        "input": "hello",
        "expected_output": "[mock:0 skills/1 tools] 你说：hello",
    }
    async with db.SessionLocal() as session:
        agent = db.AgentVersion(
            agent_id=agent_id,
            version="1",
            tenant_id=TENANT,
            model_alias="mock",
            harness="mock",
            system_prompt="synthetic",
            config=agent_config,
            status="published",
        )
        session.add(agent)
        dataset = datasets.QualityDataset(
            dataset_id=str(uuid4()),
            tenant_id=TENANT,
            subject="human:alice",
            agent_id=agent_id,
            name="p1a",
            state="frozen",
            revision=2,
            capture_ids=[case["capture_id"]],
            frozen_cases=[case],
        )
        dataset.dataset_digest = datasets.frozen_digest(dataset, [case])
        session.add(dataset)
        await session.commit()
        body = {
            "request_id": str(uuid4()),
            "dataset_id": dataset.dataset_id,
            "agent_id": agent_id,
            "agent_version": "1",
            "expected_config_digest": common.config_digest(agent),
            "consent": True,
        }
        return agent_id, body


@pytest.fixture
def regression_env(client, gateway, authn, monkeypatch):
    provider, _ = authn
    monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
    monkeypatch.setattr(tool_quality, "settings", replace(tool_quality.settings, runtime_env="dev", tool_dispatch="local"))
    for name in tool_quality.ALLOWED:
        monkeypatch.setitem(tool_quality.LOCAL_TOOLS, name, tool_quality.LOCAL_TOOLS[name].model_copy(update={"data_class": "public"}))
    agent_id, body = client.portal.call(
        _seed_regression,
        {"tools": ["ticket.get"], "quality_tools": {"policy": tool_quality.POLICY}, "data_class": "public"},
    )
    headers = bearer(provider.token({"sub": "alice", "tenant": TENANT}))
    return client, headers, agent_id, body, gateway


async def _regression_counts(agent_id):
    async with db.SessionLocal() as session:
        return {
            "parents": await session.scalar(
                select(func.count())
                .select_from(regression.QualityRegression)
                .where(regression.QualityRegression.agent_id == agent_id)
            ),
            "children": await session.scalar(
                select(func.count())
                .select_from(regression.QualityRegressionChild)
                .join(regression.QualityRegression, regression.QualityRegression.regression_id == regression.QualityRegressionChild.regression_id)
                .where(regression.QualityRegression.agent_id == agent_id)
            ),
            "runs": await session.scalar(select(func.count()).select_from(db.Run).where(db.Run.agent_id == agent_id)),
            "events": await session.scalar(
                select(func.count())
                .select_from(db.RunEventRow)
                .join(db.Run, db.Run.run_id == db.RunEventRow.run_id)
                .where(db.Run.agent_id == agent_id)
            ),
            "operations": await session.scalar(
                select(func.count())
                .select_from(db.ToolOperation)
                .join(db.Run, db.Run.run_id == db.ToolOperation.run_id)
                .where(db.Run.agent_id == agent_id)
            ),
        }


def test_regression_start_revoked_creates_no_rows(regression_env, client):
    http, headers, agent_id, body, gateway = regression_env
    gateway["decision"] = "deny"
    response = http.post("/v1/quality/regressions", headers=headers, json=body)
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "REVOKED"
    assert response.json()["detail"].startswith("REVOKED: ")
    assert client.portal.call(_regression_counts, agent_id) == {
        "parents": 0,
        "children": 0,
        "runs": 0,
        "events": 0,
        "operations": 0,
    }


def test_regression_child_dispatch_revoked_ends_explicitly_denied(regression_env, client, monkeypatch):
    http, headers, agent_id, body, gateway = regression_env

    async def no_source_recheck(*args, **kwargs):
        # source_contracts.recheck_case is a source-evidence re-check, not the
        # admission under test (frozen C-SEL-12 §3); its own suites cover it.
        return None

    monkeypatch.setattr(quality_api.source_contracts, "recheck_case", no_source_recheck)
    # The first admission (start) allows; the per-child dispatch admission is
    # revoked. Five gateway reads belong to one admission (C-batch C2: derivation + 2 catalog + 2 decisions).
    gateway["deny_after"] = 5
    dispatched = []
    original = quality_api.runner.drive

    def counting(*args, **kwargs):
        dispatched.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(quality_api.runner, "drive", counting)
    response = http.post("/v1/quality/regressions", headers=headers, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "REJECTED_NO_EFFECT", result
    assert result["children"][0]["state"] == "DENIED_REVOKED"
    assert result["children"][0]["verdict"] != "passed"
    assert result["summary"]["verified_count"] == 0 and result["summary"]["pass_rate"] is None
    assert dispatched == []
    counts = client.portal.call(_regression_counts, agent_id)
    assert counts == {"parents": 1, "children": 1, "runs": 0, "events": 0, "operations": 0}

    async def parent():
        async with db.SessionLocal() as session:
            return await session.scalar(
                select(regression.QualityRegression).where(regression.QualityRegression.agent_id == agent_id)
            )

    row = client.portal.call(parent)
    # Admission ran before any parent revision advance; the only increment is
    # the explicit denied terminal write itself.
    assert row.status == "REJECTED_NO_EFFECT" and row.revision == 2


def test_default_policy_guard(monkeypatch):
    """Guard: silently changing the default must fail here (frozen C-SEL-12 §4)."""
    monkeypatch.delenv(admission.ENFORCEMENT_FLAG, raising=False)
    assert admission.FORMAL_DISPATCH_ENFORCED is True
    # Draft-debug profile keeps its documented compatibility default (off); it is
    # not a formal/regression dispatch point and carries the recorded residual risk.
    assert admission.enforcement_enabled() is False
    monkeypatch.setenv(admission.ENFORCEMENT_FLAG, "0")
    assert admission.enforcement_enabled() is False
    monkeypatch.setenv(admission.ENFORCEMENT_FLAG, "1")
    assert admission.enforcement_enabled() is True


# ---- rejection audit trail (B3 adjudication compensation R3) ----


async def _denials(agent_id):
    async with db.SessionLocal() as session:
        return list(
            (
                await session.scalars(
                    select(db.Audit)
                    .where(
                        db.Audit.action == quality_api.DENIAL_ACTION,
                        db.Audit.object == f"agent:{agent_id}@1",
                    )
                    .order_by(db.Audit.id)
                )
            ).all()
        )


async def _stored_agent(agent_id):
    async with db.SessionLocal() as session:
        return await session.scalar(
            select(db.AgentVersion).where(db.AgentVersion.tenant_id == TENANT, db.AgentVersion.agent_id == agent_id)
        )


def test_start_rejection_writes_durable_denial_trail(regression_env, client):
    """Zero-row rejection must still be auditable: the trail is the only trace."""
    http, headers, agent_id, body, gateway = regression_env
    gateway["decision"] = "deny"
    response = http.post("/v1/quality/regressions", headers=headers, json=body)
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "REVOKED"
    assert client.portal.call(_regression_counts, agent_id) == {
        "parents": 0,
        "children": 0,
        "runs": 0,
        "events": 0,
        "operations": 0,
    }
    rows = client.portal.call(_denials, agent_id)
    assert len(rows) == 1, rows
    row, agent = rows[0], client.portal.call(_stored_agent, agent_id)
    assert row.result == "denied" and row.actor == "human:alice" and row.tenant_id == TENANT
    assert row.ts is not None
    detail = row.detail
    assert detail["reason_code"] == "REVOKED"
    assert detail["stage"] == "start"
    assert detail["purpose"] == "regression_child"
    assert detail["agent_id"] == agent_id and detail["agent_version"] == "1"
    assert detail["subject"] == "human:alice"
    assert detail["zero_side_effects"] is True and detail["zero_execution_side_effects"] is True
    assert detail["side_effects"] == "none"
    assert detail["request_id"] == body["request_id"] and detail["dataset_id"] == body["dataset_id"]
    # Binding summary is real state, not a caller declaration.
    assert detail["config_digest"] == common.config_digest(agent)
    assert detail["snapshot_digest"] == common.snapshot_digest(agent)
    assert detail["catalog_digest"] is None


def test_start_rejection_trail_is_readable_over_the_api(regression_env):
    http, headers, agent_id, body, gateway = regression_env
    gateway["decision"] = "deny"
    assert http.post("/v1/quality/regressions", headers=headers, json=body).status_code == 403
    page = http.get("/v1/quality/regressions/admission-denials", headers=headers, params={"agent_id": agent_id})
    assert page.status_code == 200, page.text
    payload = page.json()
    assert payload["action"] == quality_api.DENIAL_ACTION
    assert [item["detail"]["reason_code"] for item in payload["items"]] == ["REVOKED"]
    item = payload["items"][0]
    assert item["object"] == f"agent:{agent_id}@1" and item["result"] == "denied" and item["ts"]


def test_child_denial_writes_denial_trail(regression_env, client, monkeypatch):
    http, headers, agent_id, body, gateway = regression_env

    async def no_source_recheck(*args, **kwargs):
        return None

    monkeypatch.setattr(quality_api.source_contracts, "recheck_case", no_source_recheck)
    # C批C2：一次准入 = 派生读 + 2 catalog + 2 decisions（共 5 次网关读）。
    gateway["deny_after"] = 5
    response = http.post("/v1/quality/regressions", headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["children"][0]["state"] == "DENIED_REVOKED"
    assert client.portal.call(_regression_counts, agent_id)["runs"] == 0
    rows = client.portal.call(_denials, agent_id)
    assert len(rows) == 1, rows
    detail = rows[0].detail
    assert detail["reason_code"] == "REVOKED" and detail["stage"] == "child"
    assert detail["zero_execution_side_effects"] is True
    assert detail["side_effects"] == "quality_regression_parent_and_children_rows_only"
    assert detail["regression_id"] and detail["agent_id"] == agent_id
    assert detail["config_digest"] == common.config_digest(client.portal.call(_stored_agent, agent_id))


def test_admitted_regression_writes_no_denial_trail(regression_env, client, monkeypatch):
    """A positive path must never be confused with a rejection."""
    http, headers, agent_id, body, gateway = regression_env

    async def no_source_recheck(*args, **kwargs):
        # Same scope note as the child-denied test: the source-evidence re-check is
        # not the admission under test, and its own suites cover it.
        return None

    monkeypatch.setattr(quality_api.source_contracts, "recheck_case", no_source_recheck)
    response = http.post("/v1/quality/regressions", headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "COMPLETED", response.json()
    # Both admissions were consulted and allowed; nothing was rejected.
    assert gateway["calls"] > 0
    assert client.portal.call(_denials, agent_id) == []
