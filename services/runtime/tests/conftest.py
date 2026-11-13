"""pytest 共享夹具：为 runtime 服务的集成测试提供隔离的数据库（默认临时 SQLite；设置
RUNTIME_TEST_DATABASE_URL 时改用该库，如 make test-mysql 的 MySQL 测试库）、独立工作区目录，
以及一个已发布的示例 Agent（demo）。"""

import asyncio
import os
import re
import tempfile

import pytest
from sqlalchemy import MetaData, make_url, text
from sqlalchemy.ext.asyncio import create_async_engine


async def _reset_external_db(url: str) -> None:
    """准备外部测试库：MySQL 下先用不带库名的连接执行 CREATE DATABASE IF NOT EXISTS，再反射并删除库内
    全部表（含 alembic_version），保证随后 lifespan 中的 alembic upgrade head 从空库开始。
    为防误删业务数据，库名必须包含 "test"。"""
    u = make_url(url)
    db_name = u.database or ""
    if "test" not in db_name or not re.fullmatch(r"[A-Za-z0-9_]+", db_name):
        raise RuntimeError(f"RUNTIME_TEST_DATABASE_URL 的库名必须只含字母数字下划线且包含 'test'，当前为 {db_name!r}")
    if u.get_backend_name() == "mysql":
        server = create_async_engine(u._replace(database=None))  # URL.set(database=None) 不会清空库名
        try:
            async with server.begin() as conn:
                await conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4"))
        finally:
            await server.dispose()
    eng = create_async_engine(u)
    try:
        async with eng.begin() as conn:
            meta = MetaData()
            await conn.run_sync(meta.reflect)
            await conn.run_sync(meta.drop_all)
    finally:
        await eng.dispose()


# Isolated SQLite DB and workspace per test session; must be set before runtime.config is imported.
# （每个测试会话使用独立的 SQLite 数据库与工作区目录；必须在 runtime.config 被导入之前设置好
# 这些环境变量，因为 Settings 的默认值是在模块导入时通过 field(default_factory=...) 读取的。）
_tmp = tempfile.mkdtemp(prefix="runtime-test-")
_external_db = os.environ.get("RUNTIME_TEST_DATABASE_URL")
if _external_db:
    # 外部测试库：会话开始前清空（此时尚无事件循环，可直接 asyncio.run），schema 由 lifespan 中的迁移重建
    asyncio.run(_reset_external_db(_external_db))
    os.environ["DATABASE_URL"] = _external_db
else:
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp}/runtime.db"
os.environ["WORKSPACE_DIR"] = f"{_tmp}/ws"
os.environ["HARNESS"] = "mock"
# 策略服务地址不可达：闸口失败关闭（S8，不再回退放行）。测试经 runtime_policy_stub 注入按契约 1 实现的基线策略桩（见 _policy_stub）
os.environ["POLICY_URL"] = "http://127.0.0.1:1"
os.environ["CAPABILITY_GATEWAY_URL"] = "http://127.0.0.1:1"
os.environ["TOOL_RESULT_OFFLOAD_TOKENS"] = "20"
# 会话级 TestClient 的进程内 Worker（InMemory）也运行 reaper（S7 评审 #1）；周期扫描会接走其他用例故意留在 working 的
# 持久化 Run（如审批后关闭自动续跑、等用例自己 /resume 的 Run），因此测试期把间隔调到实际不触发。reaper 用例用自己的 Worker。
os.environ["REAPER_S"] = "3600"
# 重索引后台 worker（F4）默认关闭：会话级 TestClient 的 app 会在自己的事件循环启动 worker，与各用例
# 自建 app 的循环冲突（跨循环接管会抛 attached to a different loop）。需要 worker 的用例自行
# start_worker/stop_worker（见 test_rag_kb_reindex.py）。
os.environ.setdefault("RUNTIME_REINDEX_POLL_S", "0")
# 统一出站客户端（S9.6，runtime.net）按白名单精确匹配：测试里假网关 / 假 IdP / 假 Console 的主机名（请求实际由注入的
# MockTransport 应答，不出网）登记进白名单；越界拒绝本身由 evals/security/test_s9_egress 覆盖。
os.environ["EGRESS_ALLOWLIST"] = ",".join(
    ("http://gw.test", "http://idp", "https://idp", "http://idp.test", "http://kc.test:8180", "http://console.test:8081")
)
os.environ["CONFIDENTIAL_MODEL_ALIASES"] = (
    "default-chat"  # 测试默认允许 demo 的别名接收机密数据；阻断场景在用例中单独覆盖  # 调小阈值，便于测试触发工具结果外置逻辑
)


def _configure_test_engine():
    # Delayed import: settings must see the isolated environment above first.
    from sqlalchemy.pool import NullPool

    from runtime.state import db

    # TestClient portals and per-test loops must not share retained connections.
    db.engine = db.make_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
    db.SessionLocal.configure(bind=db.engine)


_configure_test_engine()


@pytest.fixture(scope="session", autouse=True)
def _policy_stub():
    """会话级：闸口的策略请求经基线策略桩（tests/runtime_policy_stub.py）处理；专测失败关闭的用例临时替换后须还原。"""
    import runtime_policy_stub as policy_stub

    from runtime.guard import gate

    gate.set_policy_transport_for_tests(policy_stub.transport())
    yield
    gate.set_policy_transport_for_tests(None)


@pytest.fixture(scope="session")
def client():
    """会话级 FastAPI TestClient 夹具，延迟导入 app 以确保上面的环境变量先生效。"""
    from fastapi.testclient import TestClient

    from runtime.main import app

    with TestClient(app) as c:
        c.runtime_worker = app.state.node_lifecycle.background.worker
        yield c


@pytest.fixture(scope="session", autouse=True)
def demo_agent(client):
    """自动创建并发布一个名为 demo 的示例 Agent，供本会话内所有测试用例复用。"""
    r = client.post(
        "/admin/agents",
        json={
            "agent_id": "demo",
            "version": "1",
            "system_prompt": "你是工单助手。",
            # mock harness 由平台持有循环，capability_tier 为 L2，因此允许声明高风险写工具。
            # 工具必须在此显式声明：运行时只暴露组装结果中的工具，未声明的工具不会进入执行期工具表。
            "config": {"tools": ["echo", "ticket.search", "ticket.close_batch"], "skills": [{"name": "ticket-summary"}]},
        },
    )
    assert r.status_code == 201, r.text
    assert client.post("/admin/agents/demo/versions/1/publish", json={"eval_passed": True}).status_code == 200
    return "demo"


@pytest.fixture(scope="session")
def readonly_demo_agent(client, demo_agent):
    """只读工具版示例 Agent（agent_id=demo-readonly）。

    用于不关心工具准入、但会经过 Run 准入闸的用例：demo 声明了写工具 ticket.close_batch，
    而测试环境 CAPABILITY_GATEWAY_URL 不可达时准入 fail-closed 仅允许 {ticket.get, ticket.search}
    （见 P1 批 admit_run 无条件执行），会让这些用例在附件/分页等校验之前先被 403 拦下。
    本 fixture 提供一个只声明只读工具与本地 echo 的同构 Agent，使用例走到自己要验的校验路径，
    同时**不 patch 产品准入逻辑**（准入仍真实执行并通过）。
    """
    r = client.post(
        "/admin/agents",
        json={
            "agent_id": "demo-readonly",
            "version": "1",
            "system_prompt": "你是工单只读助手。",
            # 纯本地 echo：不触发网关目录派生与 catalog/decision 双读（测试环境网关不可达时
            # 含网关工具的 Agent 会按设计 fail-closed 502 UNAVAILABLE，见 selected_admission_v1.py）。
            "config": {"tools": ["echo"], "skills": []},
        },
    )
    if r.status_code not in (201, 409):  # 409：会话内已存在
        raise AssertionError(r.text)
    published = client.post("/admin/agents/demo-readonly/versions/1/publish", json={"eval_passed": True})
    assert published.status_code in (200, 409), published.text
    return "demo-readonly"


def pytest_configure(config):
    config.addinivalue_line("markers", "auto_resume: 保留审批通过后自动入队续跑（D108），见 _manual_resume_after_approval")
    config.addinivalue_line("markers", "failover: 进程级故障注入（API×1 + Worker×2 子进程），默认跳过，-m failover 时运行")


@pytest.fixture(autouse=True)
def _manual_resume_after_approval(request, monkeypatch):
    """S7（D108）起持久化 Run 审批通过即入队，由会话级 TestClient 里的进程内 Worker 自动续跑。/resume 对这类 Run 的结果
    已是确定的（补投 + 尾随事件日志到当前末尾，见 messages.resume），但不少既有用例要在"批准之后、续跑之前"观察或改动
    状态（批准本身不执行、篡改已批准的参数、审批过期后重新审批等），自动续跑会抢在这些步骤之前执行。因此默认关闭
    审批后的自动入队，由 /resume 补投触发续跑；专测自动续跑（含 /resume 先于 / 晚于 Worker 两种时序）的用例标
    @pytest.mark.auto_resume。"""
    if request.node.get_closest_marker("auto_resume") is not None:
        return
    from runtime.api import messages

    async def _no_auto_resume(run_id: str) -> None:
        return None

    monkeypatch.setattr(messages, "continue_after_approval", _no_auto_resume)
