"""D1（2026-11-11）：selected 版本首次 0% 预发布前的 fresh 准入不再被误拒。

根因：Console 与 Runtime 曾各自从自己那张版本表推断 execution_kind。从未推送到
Runtime 的 draft 版本在 Runtime 无版本行 → admission_only，而 Console 按本地
status=draft 期望 draft_debug_run → 严格一致性校验 502，首次 0% 预发布必然失败。

修正后：Console 在调用时显式声明本次准入目的（发布闸门 purpose=publish_gate），
Runtime 按同一张映射表回执 execution_kind；两侧不再各推一套。本文件同时守护严格性：
撤权仍 403、目录漂移仍 409、回执与所声明目的矛盾仍 502，且拒绝零副作用。
"""

from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from console_api import capability_catalog, db

HEADERS = {
    "X-Console-User": "alice",
    "X-Console-Role": "ADMIN",
    "X-AI-User-Token": "synthetic-current-jwt",
}


@pytest.fixture
def upstream(monkeypatch):
    """只替身 Runtime 准入面（identity + selected-admission）；Console 侧其余走真实代码。"""
    state = {
        "admission_calls": 0,
        "outbound": [],
        "status": 200,
        "detail": "",
        "code": "",
        "kind_override": None,
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/workbench/identity":
            return httpx.Response(
                200,
                json={
                    "protocol": "workbench-v1",
                    "scope_id": "a" * 64,
                    "subject": "human:alice",
                    "tenant_id": "default",
                    "auth_method": "user",
                    "actor": None,
                    "client_id": None,
                },
            )
        assert request.url.path == "/v1/builder/selected-admission", request.url.path
        import json

        body = json.loads(request.content)
        state["admission_calls"] += 1
        state["outbound"].append(deepcopy(body))
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"detail": state["detail"], "code": state["code"]})
        payload, cfg = body["payload"], body["payload"]["config"]
        mode = "inherit" if "tools" not in cfg else "selected" if cfg["tools"] else "none"
        names = cfg.get("tools", ["echo"])
        gateway = [name for name in names if name in {"ticket.get", "ticket.search"}]
        from console_api.builder_contracts import payload_digest

        # 与真实 Runtime 同口径：execution_kind 只按请求声明的 purpose 映射；未声明
        # purpose 的（旧契约）按其版本表推断——从未推送的 draft 在此只能是 admission_only。
        kind = state["kind_override"] or (
            {
                "publish_gate": "formal_run",
                "draft_run": "draft_debug_run",
                "formal_run": "formal_run",
                "regression_child": "regression_child",
            }.get(body.get("purpose"), "admission_only")
        )
        return httpx.Response(
            200,
            json={
                "protocol": "selected-admission-v1",
                "agent_id": body["agent_id"],
                "version": body["version"],
                "tenant_id": "default",
                "subject": "human:alice",
                "config_digest": payload_digest(payload),
                "tool_mode": mode,
                "effective_tools": names,
                "admission": {
                    "decision": "admitted",
                    "reason_code": None,
                    "tools": [{"name": n, "schema_digest": "d" * 64, "decision": "allow"} for n in gateway],
                },
                "catalog_digest": "c" * 64,
                "admitted_tools_source": "gateway_catalog" if gateway else "not_applicable",
                "executes_actions": bool(gateway),
                "quality_eligible": bool(gateway),
                "authorizes_actions": False,
                "snapshot_guaranteed": False,
                "execution_kind": kind,
                "dispatch_state": "none",
                "continuation_available": False,
                "recovery_semantics": "readonly_recovery",
            },
        )

    monkeypatch.setattr(capability_catalog, "_runtime_transport", httpx.MockTransport(handler))
    return state


def _draft(c, config=None):
    agent = "d1-" + uuid4().hex[:10]
    body = {
        "agent_id": agent,
        "version": "1",
        "system_prompt": "public synthetic selected",
        "config": {"tools": ["ticket.get"], "data_class": "public"} if config is None else config,
    }
    created = c.post("/agents", json=body, headers=HEADERS)
    assert created.status_code == 201, created.text
    return agent, created.json()


async def _row(agent):
    async with db.SessionLocal() as session:
        return await session.scalar(
            select(db.AgentVersion).where(db.AgentVersion.agent_id == agent, db.AgentVersion.version == "1")
        )


def _pre_release(**extra):
    return {"canary_percent": 0, "canary_allowlist": ["human:alice"]} | extra


def test_first_zero_percent_publish_of_unpushed_draft_admits(c, runtime, upstream):
    """首次 0% 预发布：Runtime 无该版本行也必须通过（修复前此处必然 502）。"""
    agent, _ = _draft(c)
    published = c.post(f"/agents/{agent}/versions/1/publish", json=_pre_release(), headers=HEADERS)
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    assert upstream["admission_calls"] == 1
    assert upstream["outbound"][0]["purpose"] == "publish_gate"
    snapshot_bodies = [body for method, path, body in runtime.calls if path == "/admin/agents"]
    assert snapshot_bodies and snapshot_bodies[-1]["config"]["tools"] == ["ticket.get"]
    assert c.portal.call(_row, agent).status == "published"


def test_first_publish_revocation_stays_403_without_side_effects(c, runtime, upstream):
    """撤权：发布闸门仍以 Runtime 原因码拒绝，版本行/revision 与 Runtime 推送均不变。"""
    agent, draft = _draft(c)
    upstream.update(
        status=403, detail="REVOKED: current tool authorization denied or requires separate approval", code="REVOKED"
    )
    before = len(runtime.calls)
    denied = c.post(f"/agents/{agent}/versions/1/publish", json=_pre_release(), headers=HEADERS)
    assert denied.status_code == 403, denied.text
    assert denied.json()["detail"].startswith("REVOKED: ")
    assert len(runtime.calls) == before  # 未推送快照、未调用 Runtime 发布
    row = c.portal.call(_row, agent)
    assert (row.status, row.revision, row.config) == ("draft", draft["revision"], {"tools": ["ticket.get"], "data_class": "public"})


def test_first_publish_catalog_drift_stays_409_without_side_effects(c, runtime, upstream):
    """工具目录漂移：仍 409 SCHEMA_STALE，版本保持 draft 且未推送。"""
    agent, draft = _draft(c)
    upstream.update(status=409, detail="SCHEMA_STALE: tool schema changed; read current admission again", code="SCHEMA_STALE")
    before = len(runtime.calls)
    denied = c.post(f"/agents/{agent}/versions/1/publish", json=_pre_release(), headers=HEADERS)
    assert denied.status_code == 409, denied.text
    assert denied.json()["detail"].startswith("SCHEMA_STALE: ")
    assert len(runtime.calls) == before
    row = c.portal.call(_row, agent)
    assert (row.status, row.revision) == ("draft", draft["revision"])


def test_receipt_kind_contradicting_declared_purpose_is_still_rejected(c, runtime, upstream):
    """不为通过而放宽：回执种类与本次声明目的矛盾仍是 502，版本不变、不推送。"""
    agent, _ = _draft(c)
    upstream["kind_override"] = "draft_debug_run"  # publish_gate 应得 formal_run
    before = len(runtime.calls)
    denied = c.post(f"/agents/{agent}/versions/1/publish", json=_pre_release(), headers=HEADERS)
    assert denied.status_code == 502, denied.text
    assert denied.json()["detail"] == "UNAVAILABLE: Runtime selected admission dispatch semantics invalid"
    assert len(runtime.calls) == before
    assert c.portal.call(_row, agent).status == "draft"
