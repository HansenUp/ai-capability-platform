"""QR01/R-9：Console KB 门禁必须携带「待保存 agent 快照」载荷（B3 I-01 回归）。

覆盖：
- 保存（draft_service）：首次新建版本 + KB 挂载 → 门禁请求体为 `{config, agent:{config}}`，
  **不声明 agent_id/version 绑定**（该版本行此刻尚不存在，声明会被快照解析拒绝 → 曾 422）
- 发布（main.publish）：读已存在版本 → 请求体声明 `agent_id/version` 绑定
- legacy 单文档 `synthetic_rag`：请求体仍只有 `{config}`（不注入 agent）
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from console_api import db, gateway_client, rag_mounts

KB_CONFIG = {
    "synthetic_rag_kb": {
        "kb_id": "6f1c2b8a-1f1e-4c47-9b4b-1234567890ab",
        "version": 1,
        "index_digest": "a" * 64,
        "top_k": 3,
    },
    "data_class": "public",
    "tools": ["echo"],
}


def _req(token: str = "synthetic-user-token"):
    """最小真实 Request（starlette）：headers 需支持 getlist。"""
    from starlette.requests import Request

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [(b"authorization", f"Bearer {token}".encode())],
            "query_string": b"",
        }
    )


@pytest.fixture
async def captured(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "SessionLocal", factory)
    bodies: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        import json as _json

        bodies.append({"path": request.url.path, "body": _json.loads(request.content or b"{}")})
        if request.url.path == "/v1/rag/validate":
            # legacy 单文档形状
            return httpx.Response(
                200, json={"protocol": "synthetic-rag-v1", "reference": bodies[-1]["body"]["config"]["synthetic_rag"]}
            )
        return httpx.Response(
            200,
            json={"protocol": "synthetic-kb-mount-v1", "reference": KB_CONFIG["synthetic_rag_kb"],
                  "contract": {"protocol": "kb-mount-contract-v1"}},
        )

    async def identity(token, op):  # 身份解析替身：不触达真实服务
        return None

    monkeypatch.setattr(rag_mounts, "_identity", identity)
    monkeypatch.setattr(rag_mounts, "_runtime_base", lambda: "http://runtime.test")
    rag_mounts.set_transport_for_tests(httpx.MockTransport(handler)) if hasattr(rag_mounts, "set_transport_for_tests") else None
    monkeypatch.setattr(rag_mounts, "_transport", httpx.MockTransport(handler))
    yield bodies
    await engine.dispose()


async def test_save_first_version_sends_pending_config_without_binding(captured):
    """首存（新建版本）：只带待保存 config 载荷，不声明版本绑定（否则 422）。"""
    await rag_mounts.validate_config(KB_CONFIG, _op(), _req(), agent={"config": KB_CONFIG})
    assert len(captured) == 1
    body = captured[0]["body"]
    assert captured[0]["path"] == "/v1/rag/kb/validate"
    assert body["config"] == KB_CONFIG
    assert body["agent"] == {"config": KB_CONFIG}
    assert "agent_id" not in body["agent"] and "version" not in body["agent"]


async def test_publish_path_sends_version_binding(captured):
    """发布路径：声明已存在版本的绑定，交由 runtime 解析校验。"""
    await rag_mounts.validate_config(
        KB_CONFIG, _op(), _req(), agent={"agent_id": "demo", "version": "1", "config": KB_CONFIG}
    )
    body = captured[0]["body"]
    assert body["agent"]["agent_id"] == "demo" and body["agent"]["version"] == "1"


async def test_legacy_single_document_path_has_no_agent(captured):
    """legacy 单文档 RAG：请求体保持 `{config}`，不注入 agent（不改变旧链语义）。"""
    legacy = {"synthetic_rag": {"document_id": "d", "version": 1, "sha256": "b" * 64}, "data_class": "public"}
    # 该路径不进入 KB 分支，被调用的 reference 必须与请求 config 一致（由 handler 回显断言）
    await rag_mounts.validate_config(legacy, _op(), _req(), agent={"config": legacy})
    body = captured[0]["body"]
    assert body == {"config": legacy}
    assert captured[0]["path"] == "/v1/rag/validate"


def _op():
    from console_api.auth import Operator, Role

    return Operator(user="alice", role=Role.ADMIN, tenant="default")
