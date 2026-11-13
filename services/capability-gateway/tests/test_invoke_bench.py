"""F3 切片2：调用测试台（/capabilities/{cid}/invoke-test）。

覆盖判据 F3-MCP-05（真实通道调用到达连接器 + 耗时）与 F3-MCP-06（test invocation 强制标记、
write 级 dry_run 声明防护、审计三可读、不是 Run）：
- 真实 httpx 路径到达连接器（Upstream 替身记录请求），携带服务端强制的 X-AI-Test-Invocation
- 写级未声明 dry_run → 409 + 审计；声明但能力不支持 dry_run → 409 + 审计（顺序在合规校验之前）
- 写级声明且支持 → 转发 dry_run=true（影响预演，不产生业务写）
- 每次试跑（成功/拒绝/不可达）都留 append-only 审计；预览脱敏
- 不绑定 Run（请求不带 X-AI-Run-Id），网关侧不创建 Run 域对象
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from gateway_testkit import CONNECTOR_URL, Upstream

from capability_gateway import main, state
from capability_gateway.invoke_test import _redact
from capability_gateway.registry import Capability

c = TestClient(main.app)
REG = {"name": "mcp-bench", "endpoint": CONNECTOR_URL, "protocol": "rest", "system": "bench", "version": "1"}
# 连接器 manifest 侧全部只读合规（risk 由能力登记侧决定）
MANIFEST = [
    {"name": "bench.read", "annotations": {"readOnlyHint": True}, "input_schema": {"type": "object"}},
    {"name": "bench.write", "annotations": {"readOnlyHint": True}, "input_schema": {"type": "object"}},
    {"name": "bench.nodry", "annotations": {"readOnlyHint": True}, "input_schema": {"type": "object"}},
]


def dev(up: Upstream) -> dict[str, str]:
    """开发态调用头：用户令牌 + 受信网关客户端标识。"""
    return {"Authorization": f"Bearer {up.idp.user_token()}", "X-Gateway-Client": "ai-runtime-svc"}


@pytest.fixture
def bench(up: Upstream) -> Upstream:
    """active 连接器 + 三个能力：read / write 声明支持 dry_run / write 未声明。"""
    up.manifest = [dict(t) for t in MANIFEST]
    assert c.post("/mcp/servers", json=REG).status_code == 201
    for cid, name, risk, dry in (
        ("cap.bench.read", "bench.read", "read", False),
        ("cap.bench.write", "bench.write", "write_low", True),
        ("cap.bench.nodry", "bench.nodry", "write_low", False),
    ):
        state.catalog._caps[cid] = Capability(
            id=cid, name=name, description="测试台用", input_schema={"type": "object"},
            connector="mcp-bench", risk_level=risk, supports_dry_run=dry,
        )
    return up


def test_read_invoke_forwards_test_marker_and_audits(up: Upstream, bench: Upstream) -> None:
    h = dev(up)
    up.connector.clear()
    r = c.post("/capabilities/cap.bench.read/invoke-test", json={"arguments": {"q": "GW200"}}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["test_invocation"] is True and body["ok"] is True and body["duration_ms"] >= 0
    assert body["audit_id"] and body["capability_id"] == "cap.bench.read"
    req = up.connector[-1]
    assert req.headers["x-ai-test-invocation"] == "1"  # 服务端强制附加
    assert "x-ai-run-id" not in req.headers  # 测试台不是 Run
    audits = c.get("/capabilities/cap.bench.read/invoke-tests", headers=h).json()
    assert len(audits) == 1 and audits[0]["id"] == body["audit_id"]
    assert audits[0]["ok"] is True and audits[0]["status_code"] == 200 and len(audits[0]["output_digest"]) == 64


def test_write_requires_dry_run_declaration_and_leaves_audit(up: Upstream, bench: Upstream) -> None:
    h = dev(up)
    up.connector.clear()
    r = c.post("/capabilities/cap.bench.write/invoke-test", json={"arguments": {}}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "write_dry_run_required"
    assert not up.connector  # 零业务调用
    audits = c.get("/capabilities/cap.bench.write/invoke-tests", headers=h).json()
    assert audits and audits[0]["error_code"] == "write_dry_run_required" and audits[0]["ok"] is False

    # 声明 dry_run 且能力支持 → 转发 dry_run=true（影响预演）
    r = c.post("/capabilities/cap.bench.write/invoke-test", json={"arguments": {"ids": ["T-1"]}, "dry_run_declared": True}, headers=h)
    assert r.status_code == 200, r.text
    assert json.loads(up.connector[-1].content)["dry_run"] is True


def test_dry_run_unsupported_when_capability_does_not_declare(up: Upstream, bench: Upstream) -> None:
    h = dev(up)
    up.connector.clear()
    r = c.post("/capabilities/cap.bench.nodry/invoke-test", json={"arguments": {}, "dry_run_declared": True}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "dry_run_unsupported"
    assert not up.connector
    audits = c.get("/capabilities/cap.bench.nodry/invoke-tests", headers=h).json()
    assert audits[0]["error_code"] == "dry_run_unsupported" and audits[0]["dry_run_declared"] is True


def test_unknown_and_unreachable_are_honest(up: Upstream, bench: Upstream) -> None:
    h = dev(up)
    assert c.post("/capabilities/cap.nope/invoke-test", json={"arguments": {}}, headers=h).status_code == 404
    up.connector_down = True
    up.connector.clear()
    r = c.post("/capabilities/cap.bench.read/invoke-test", json={"arguments": {}}, headers=h)
    assert r.status_code == 502 and r.json()["code"] == "connector_unreachable"
    audits = c.get("/capabilities/cap.bench.read/invoke-tests", headers=h).json()
    assert audits and audits[0]["error_code"] == "connector_unreachable"


def test_mcp_list_output_is_audited_not_500(up: Upstream, bench: Upstream) -> None:
    """回归：MCP tools/call 结果为数组时，审计预览不得因 dict-only 校验而 500（曾实测 500）。"""
    from capability_gateway.catalog import InvokeTestRecord

    preview = _redact([{"type": "text", "text": "hello"}])
    assert isinstance(preview, list) and preview[0]["type"] == "text"
    rec = InvokeTestRecord(id="x", capability_id="cap.x", tool="t", tenant="default", actor="a", operator="",
                           risk_level="read", dry_run_declared=False, status_code=200, ok=True, duration_ms=1.0,
                           output_digest="0" * 64, output_preview=preview, error_code=None, created_at=1.0)
    assert rec.output_preview[0]["text"] == "hello"


def test_preview_redacts_sensitive_keys(up: Upstream, bench: Upstream) -> None:
    """脱敏预览：敏感键掩码、长文本截断；output_digest 对原文可对账（原文不入审计）。"""
    from capability_gateway.invoke_test import _redact

    raw = {"phone": "13800000000", "note": "x" * 400, "items": [1, 2, 3, 4], "nested": {"email": "a@b.c"}}
    preview = _redact(raw)
    assert preview["phone"] == "***" and preview["nested"]["email"] == "***"
    assert preview["note"].endswith("…") and len(preview["note"]) == 121
    assert preview["items"] == [1, 2, 3, "…"]
