"""F4 切片2：KB 重索引任务队列（轻量异步）。

覆盖：
- 入队真实落库（queued）→ worker claim → 置 running → 复用既有建版本实现产出下一个不可变版本 → succeeded(to_version)；
- 同一 KB 有 queued/running 任务时再次入队 → 409 ``reindex_in_progress``；任务终结后闸门释放；
- 同一 request_id 逐字重放返回原任务（幂等），payload 不同 → 409；
- 失败如实：KB revision 在排队后变化 → failed(KB_REVISION_CHANGED)、error 可读、既有 active 版本不变；
- RUNTIME_REINDEX_POLL_S=0 不启动 worker（任务停在 queued）；显式启动 worker 时真实后台消费；
- 权限沿用既有建版本 ACL：owner 入队，跨租户/未授权 404；
- 既有同步端点 POST /index-versions 语义不变（本模块只加异步路径）。

测试期在模块导入时把 RUNTIME_REINDEX_POLL_S 置 0：会话级 app 的 lifespan 因此不启动 worker，
队列只由用例显式触发（避免后台 worker 抢走断言中的 queued 任务）。
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

os.environ["RUNTIME_REINDEX_POLL_S"] = "0"  # 早于会话 TestClient 的 lifespan：worker 默认关闭，由用例显式启停

from runtime.api import auth, rag_kb_v1  # noqa: E402
from runtime.rag import kb_reindex  # noqa: E402
from runtime.rag.kb import RagKbIndexVersion  # noqa: E402
from runtime.state import db  # noqa: E402

CHUNK_A = "合成事实A：产品GW200的保修期为三年，自交付日起计算。"
CHUNK_B = "合成事实B：退款申请必须在购买后30天内提出，周期为15个工作日。"


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch):
    provider = IdP()
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    app = FastAPI()
    app.include_router(rag_kb_v1.router)
    tenant = "reindex-" + uuid4().hex[:10]
    with TestClient(app) as http:
        yield http, provider, tenant
    auth.set_transport_for_tests(None)


def headers(setup, sub="alice", tenant=None):
    _, provider, default_tenant = setup
    return bearer(provider.token({"tenant": tenant or default_tenant, "sub": sub}))


def create_kb_with_docs(setup, docs=(("policy.txt", CHUNK_A * 3), ("faq.md", CHUNK_B * 2))):
    http, _, _ = setup
    created = http.post("/v1/rag/kb/kbs", headers=headers(setup), json={"request_id": str(uuid4()), "name": "重索引库"})
    assert created.status_code == 201, created.text
    kb_id = created.json()["kb_id"]
    for filename, content in docs:
        response = http.post(
            f"/v1/rag/kb/kbs/{kb_id}/documents",
            headers=headers(setup),
            json={"request_id": str(uuid4()), "filename": filename, "content": content, "synthetic": True},
        )
        assert response.status_code == 201, response.text
    detail = http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup)).json()
    return kb_id, detail["revision"]


def enqueue(setup, kb_id, revision, **updates):
    http, _, _ = setup
    return http.post(
        f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": True, **updates},
    )


def build_sync(setup, kb_id, revision, **updates):
    http, _, _ = setup
    return http.post(
        f"/v1/rag/kb/kbs/{kb_id}/index-versions",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": True, **updates},
    )


async def read_job(job_id: str) -> kb_reindex.KbReindexJob | None:
    async with db.SessionLocal() as session:
        return await session.get(kb_reindex.KbReindexJob, job_id, populate_existing=True)


async def wait_terminal(job_id: str, timeout_s: float = 5.0) -> kb_reindex.KbReindexJob:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        job = await read_job(job_id)
        assert job is not None
        if job.status in (kb_reindex.STATUS_SUCCEEDED, kb_reindex.STATUS_FAILED):
            return job
        await asyncio.sleep(0.05)
    raise AssertionError("reindex job did not reach a terminal state in time")


async def drain_until_terminal(job_id: str) -> kb_reindex.KbReindexJob:
    """顺序处理队列直到目标任务终结（会话共享库，可能残留其他用例的任务行）。"""
    for _ in range(50):
        job = await read_job(job_id)
        assert job is not None
        if job.status in (kb_reindex.STATUS_SUCCEEDED, kb_reindex.STATUS_FAILED):
            return job
        await kb_reindex.process_next()
    raise AssertionError("reindex job was not processed within 50 queue steps")


# ---- 入队 + worker 真实产出下一版本 ----


async def test_enqueue_then_worker_builds_next_immutable_version(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    preview = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/chunking/preview",
        headers=headers(setup),
        json={"chunking": {"strategy": "char-fixed", "size": 256, "overlap": 32}, "limit": 20},
    )
    assert preview.status_code == 200, preview.text

    queued = enqueue(setup, kb_id, revision, chunking={"strategy": "char-fixed", "size": 256, "overlap": 32})
    assert queued.status_code == 202, queued.text
    body = queued.json()
    assert body["status"] == "queued" and body["in_progress"] is True and body["replayed"] is False
    assert body["to_version"] is None and body["from_version"] is None  # 尚无索引版本
    job_id = body["job_id"]
    # 入队只落任务行，不建版本（同步语义未被改写）
    versions = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup)).json()
    assert versions["items"] == []

    assert await kb_reindex.process_next() is not None
    job = await drain_until_terminal(job_id)
    assert job.status == "succeeded" and job.to_version == 1 and job.started_at and job.finished_at
    assert job.open_key is None  # 终结即释放并发闸门

    detail = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()
    assert detail["status"] == "active" and detail["chunking_version"] == preview.json()["chunking_version"]
    # 复用同一份切分实现：worker 产出的 chunks 与 preview 逐字一致
    assert detail["chunks"][: len(preview.json()["items"])] == preview.json()["items"]
    assert detail["owner"] == "human:alice"  # 版本归属如实记录请求人

    # 单条查询与列表（最新在前）
    single = http.get(f"/v1/rag/kb/reindex-jobs/{job_id}", headers=headers(setup))
    assert single.status_code == 200 and single.json()["to_version"] == 1
    listed = http.get(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=headers(setup)).json()
    assert [item["job_id"] for item in listed["items"]] == [job_id]


async def test_second_enqueue_conflicts_then_releases_after_success(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    first = enqueue(setup, kb_id, revision)
    assert first.status_code == 202

    conflict = enqueue(setup, kb_id, revision)
    assert conflict.status_code == 409
    assert "reindex_in_progress" in conflict.json()["detail"]
    assert conflict.headers.get("X-KB-Code") == "KB_REINDEX_IN_PROGRESS"
    # 冲突不产生第二行
    listed = http.get(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=headers(setup)).json()
    assert len(listed["items"]) == 1

    await drain_until_terminal(first.json()["job_id"])
    detail = http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup)).json()
    second = enqueue(setup, kb_id, detail["revision"])
    assert second.status_code == 202, second.text  # 终结后闸门释放
    assert second.json()["from_version"] == 1


async def test_request_id_replay_is_idempotent_and_payload_bound(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    request_id = str(uuid4())
    payload = {"request_id": request_id, "expected_kb_revision": revision, "confirm": True}
    first = http.post(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=headers(setup), json=payload)
    replay = http.post(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=headers(setup), json=payload)
    assert first.status_code == replay.status_code == 202
    assert replay.json()["replayed"] is True and replay.json()["job_id"] == first.json()["job_id"]

    mismatch = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs",
        headers=headers(setup),
        json=payload | {"chunking": {"strategy": "paragraph", "size": 256, "overlap": 0}},
    )
    assert mismatch.status_code == 409 and "reindex_request_mismatch" in mismatch.json()["detail"]


# ---- 失败如实 + 既有活跃版本不变 ----


async def test_failure_marks_failed_and_keeps_existing_active_version(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    built = build_sync(setup, kb_id, revision)
    assert built.status_code == 201, built.text
    v1_digest = built.json()["index_digest"]

    detail = http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup)).json()
    job = enqueue(setup, kb_id, detail["revision"]).json()
    # 排队后 KB 被编辑：revision 变化 → 任务按 CAS 失败，不静默覆盖
    edited = http.put(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup), json={"name": "改名", "expected_revision": detail["revision"]})
    assert edited.status_code == 200

    assert await kb_reindex.process_next() is not None
    failed = await drain_until_terminal(job["job_id"])
    assert failed.status == "failed" and failed.finished_at and failed.open_key is None
    assert "KB_REVISION_CHANGED" in (failed.error or "")

    # 既有活跃版本不变（版本不可变 + 失败不破坏已有挂载）
    versions = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup)).json()
    assert [item["version"] for item in versions["items"]] == [1]
    assert versions["items"][0]["status"] == "active" and versions["items"][0]["index_digest"] == v1_digest
    assert versions["active_version"] == 1
    # 失败后闸门释放：可以重新入队
    current = http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup)).json()
    assert enqueue(setup, kb_id, current["revision"]).status_code == 202


# ---- worker 开关 + 真实后台消费 ----


async def test_worker_disabled_at_zero_and_enabled_interval(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RUNTIME_REINDEX_POLL_S", "0")
    assert kb_reindex.poll_interval_s() == 0.0
    await kb_reindex.start_worker()
    assert kb_reindex.worker_running() is False
    await kb_reindex.stop_worker()

    monkeypatch.setenv("RUNTIME_REINDEX_POLL_S", "not-a-number")
    assert kb_reindex.poll_interval_s() == kb_reindex.DEFAULT_POLL_S  # 非法值如实回落默认，不静默变成 0
    monkeypatch.setenv("RUNTIME_REINDEX_POLL_S", "2")
    assert kb_reindex.poll_interval_s() == 2.0


async def test_background_worker_consumes_queue(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    queued = enqueue(setup, kb_id, revision).json()
    await kb_reindex.start_worker(interval_s=0.05)
    try:
        assert kb_reindex.worker_running() is True
        job = await wait_terminal(queued["job_id"])
        assert job.status == "succeeded" and job.to_version == 1
    finally:
        await kb_reindex.stop_worker()
    assert kb_reindex.worker_running() is False


async def test_stop_worker_never_awaits_task_from_another_event_loop(monkeypatch: pytest.MonkeyPatch):
    """同一进程存在第二个 app 实例（另一个事件循环）时：stop_worker 不接管、不跨循环 await 该任务
    （否则会抛 "attached to a different loop"，并让那个实例的 worker 失效）。"""
    monkeypatch.setenv("RUNTIME_REINDEX_POLL_S", "30")
    await kb_reindex.start_worker()
    assert kb_reindex.worker_running() is True
    kb_reindex._worker_loop = object()  # 视为别的循环持有
    try:
        await kb_reindex.stop_worker()  # 本循环不应触碰它
        assert kb_reindex.worker_running() is True
    finally:
        kb_reindex._worker_loop = asyncio.get_running_loop()
        await kb_reindex.stop_worker()
    assert kb_reindex.worker_running() is False
    await kb_reindex.start_worker()  # 清理后可以重新启动（不遗留全局状态）
    assert kb_reindex.worker_running() is True
    await kb_reindex.stop_worker()


# ---- 权限：owner 入队，跨租户/未授权 404 ----


async def test_acl_and_cross_tenant_404(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    job = enqueue(setup, kb_id, revision).json()
    other = headers(setup, tenant="reindex-other-" + uuid4().hex[:8])
    assert http.post(
        f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs",
        headers=other,
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": True},
    ).status_code == 404
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=other).status_code == 404
    assert http.get(f"/v1/rag/kb/reindex-jobs/{job['job_id']}", headers=other).status_code == 404
    # 同租户但未授权的第二个主体：入队需要 owner（与既有建版本一致）
    stranger = headers(setup, sub="stranger")
    assert http.post(
        f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs",
        headers=stranger,
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": True},
    ).status_code == 404
    # 授权主体（非 owner）可看任务列表，但不能入队
    assert http.put(
        f"/v1/rag/kb/kbs/{kb_id}/access",
        headers=headers(setup),
        json={"active": True, "subjects": ["human:alice", "human:bob"], "groups": [], "roles": []},
    ).status_code == 200
    bob = headers(setup, sub="bob")
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=bob).status_code == 200
    assert http.get(f"/v1/rag/kb/reindex-jobs/{job['job_id']}", headers=bob).status_code == 200
    assert http.post(
        f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs",
        headers=bob,
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": True},
    ).status_code == 404


async def test_enqueue_requires_confirmation_and_current_revision(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    unconfirmed = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": False},
    )
    assert unconfirmed.status_code == 422
    stale = enqueue(setup, kb_id, revision + 5)
    assert stale.status_code == 409
    # 未入队成功：没有任务行，也没有版本行
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=headers(setup)).json()["items"] == []
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup)).json()["items"] == []


# ---- 既有同步端点不受影响 ----


async def test_sync_build_endpoint_still_synchronous(setup):
    http, _, _ = setup
    kb_id, revision = create_kb_with_docs(setup)
    built = build_sync(setup, kb_id, revision)
    assert built.status_code == 201 and built.json()["version"] == 1
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs", headers=headers(setup)).json()["items"] == []
    async with db.SessionLocal() as session:
        versions = list((await session.scalars(select(RagKbIndexVersion).where(RagKbIndexVersion.kb_id == kb_id))).all())
    assert [item.version for item in versions] == [1]
