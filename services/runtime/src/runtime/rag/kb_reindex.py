"""R-KB 重索引任务队列（F4 切片2）：轻量异步重索引，复用既有建版本实现。

语义：
- 任务行 ``t_rag_kb_reindex_job``：``queued → running → succeeded(to_version) | failed(error)``；
- 并发：同一 KB 同时只允许一条未终结任务，由 ``open_key`` 唯一约束在数据库层保证
  （queued/running 时等于 kb_id，终结置 NULL），不依赖"先查后插"的竞态窗口；
- worker：轮询 queued，用条件更新（``WHERE status='queued'`` + rowcount）claim 后调用
  ``kb.build_version_index``——与同步端点同一个切分/嵌入/指纹实现，并沿用既有的下一个版本号、
  旧 active 置 retired、KB revision +1 与审计语义；任一失败只把任务置 failed 并如实记录错误，
  既有 active 版本与能力挂载不受影响（版本不可变语义保持）；
- ``RUNTIME_REINDEX_POLL_S``（默认 2 秒；0 = 不启动 worker，任务停在 queued，测试/运维可手动触发
  ``process_next``）；
- 既有 ``POST /kbs/{kb_id}/index-versions`` 的同步语义完全不变（本模块不改它）。

身份：任务只保存 ``requested_by``（请求时的已验签人类主体），worker 执行时不持有用户令牌；
审计行如实记录 actor=requested_by 且 detail 标注 ``deferred=true`` / ``job_id``，不伪造当前在线会话。
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, UniqueConstraint, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from runtime.api.auth import Principal
from runtime.rag import kb
from runtime.rag.kb import KbError, RagKb, RagKbIndexVersion
from runtime.state import db
from runtime.state.db import Base, UTCDateTime

log = logging.getLogger("runtime.rag.kb_reindex")

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
OPEN_STATUSES = (STATUS_QUEUED, STATUS_RUNNING)
DEFAULT_POLL_S = 2.0


class KbReindexJob(Base):
    """一条异步重索引任务；``open_key`` 是并发闸门（未终结 = kb_id，终结 = NULL）。"""

    __tablename__ = "t_rag_kb_reindex_job"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(36), ForeignKey("t_rag_kb.kb_id"))
    tenant_id: Mapped[str] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default=STATUS_QUEUED)
    from_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(512), nullable=True)
    chunking_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    embedding_model: Mapped[str] = mapped_column(String(64))
    neural_models: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    document_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    expected_kb_revision: Mapped[int] = mapped_column(Integer)
    request_id: Mapped[str] = mapped_column(String(36))
    request_digest: Mapped[str] = mapped_column(String(64))
    open_key: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    __table_args__ = (
        UniqueConstraint("tenant_id", "requested_by", "request_id", name="uq_rag_kb_reindex_request"),
        UniqueConstraint("open_key", name="uq_rag_kb_reindex_open"),
        # 与迁移 0025 同名（迁移是既成事实；复合索引覆盖按 KB 列任务 + 新兴优先）
        Index("ix_t_rag_kb_reindex_job_kb", "kb_id", "created_at"),
        Index("ix_t_rag_kb_reindex_job_status", "status"),
    )


def job_view(job: KbReindexJob) -> dict[str, Any]:
    return {
        "job_id": job.id,
        "kb_id": job.kb_id,
        "requested_by": job.requested_by,
        "status": job.status,
        "from_version": job.from_version,
        "to_version": job.to_version,
        "error": job.error,
        "chunking": job.chunking_json,
        "embedding_model": job.embedding_model,
        "document_ids": job.document_ids,
        "expected_kb_revision": job.expected_kb_revision,
        "in_progress": job.status in OPEN_STATUSES,
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def request_digest(payload: dict[str, Any]) -> str:
    """入队请求指纹：同一 request_id 的重放必须逐字相同。"""
    return kb._sha(kb.canonical(payload))


async def open_job(session: AsyncSession, kb_id: str) -> KbReindexJob | None:
    return await session.scalar(
        select(KbReindexJob).where(KbReindexJob.kb_id == kb_id, KbReindexJob.status.in_(OPEN_STATUSES)).limit(1)
    )


async def enqueue(
    session: AsyncSession,
    principal: Principal,
    row: RagKb,
    *,
    request_id: str,
    chunking: dict[str, Any],
    embedding_model: str,
    neural_models: dict[str, Any] | None,
    document_ids: list[str] | None,
    expected_kb_revision: int,
    digest: str,
) -> tuple[KbReindexJob, bool]:
    """入队一条 queued 任务；返回 (任务, 是否重放)。

    同一 request_id 且请求逐字相同 → 返回既有任务（幂等重放）；不同 → KbError(KB_REINDEX_REQUEST_MISMATCH)。
    同一 KB 已有 queued/running → KbError(KB_REINDEX_IN_PROGRESS)；并发插入由唯一约束兜底（同样 409）。
    """
    existing = await session.scalar(
        select(KbReindexJob).where(
            KbReindexJob.tenant_id == principal.tenant_id,
            KbReindexJob.requested_by == principal.subject,
            KbReindexJob.request_id == request_id,
        )
    )
    if existing is not None:
        if existing.request_digest != digest:
            raise KbError("KB_REINDEX_REQUEST_MISMATCH", "knowledge base reindex request payload mismatch")
        return existing, True
    if await open_job(session, row.kb_id) is not None:
        raise KbError("KB_REINDEX_IN_PROGRESS", "a queued or running reindex job already exists for this knowledge base")
    job = KbReindexJob(
        id=str(uuid4()),
        kb_id=row.kb_id,
        tenant_id=principal.tenant_id,
        requested_by=principal.subject,
        status=STATUS_QUEUED,
        from_version=row.active_version,
        to_version=None,
        error=None,
        chunking_json=chunking,
        embedding_model=embedding_model,
        neural_models=neural_models,
        document_ids=document_ids,
        expected_kb_revision=expected_kb_revision,
        request_id=request_id,
        request_digest=digest,
        open_key=row.kb_id,
    )
    session.add(job)
    try:
        await session.flush()  # 唯一约束在此判定；由调用方与审计行一起提交（不产生半写）
    except IntegrityError:
        await session.rollback()
        raise KbError("KB_REINDEX_IN_PROGRESS", "a queued or running reindex job already exists for this knowledge base") from None
    return job, False


async def _fail(job_id: str, code: str, message: str) -> None:
    """把任务置 failed（独立事务）：不改动任何版本行，既有 active 版本保持可用。"""
    async with db.SessionLocal() as session:
        job = await session.get(KbReindexJob, job_id, populate_existing=True)
        if job is None or job.status not in OPEN_STATUSES:
            return
        job.status = STATUS_FAILED
        job.error = f"{code}: {message}"[:512]
        job.finished_at = datetime.now(UTC)
        job.open_key = None  # 终结即释放并发闸门（同 KB 可以再入队）
        await session.commit()


async def _build(session: AsyncSession, job: KbReindexJob) -> int:
    """在同一事务内构建下一个不可变版本并终结任务；失败抛出（由调用方回滚并置 failed）。"""
    row = await session.get(RagKb, job.kb_id, populate_existing=True)
    if row is None or row.tenant_id != job.tenant_id:
        raise KbError("KB_UNAVAILABLE", "knowledge base unavailable")
    if row.revision != job.expected_kb_revision:
        raise KbError("KB_REVISION_CHANGED", "knowledge base changed after the job was queued; re-read and enqueue again")
    documents = await kb.load_documents(session, row.kb_id)
    if job.document_ids is not None:
        wanted = set(job.document_ids)
        documents = [document for document in documents if document.kb_doc_id in wanted]
        if len(documents) != len(wanted):
            raise KbError("KB_DOCUMENT_UNAVAILABLE", "knowledge base document unavailable")
    chunking = kb.ChunkingConfig.model_validate(job.chunking_json)
    built = kb.build_version_index(row.kb_id, documents, chunking, job.embedding_model, job.neural_models)
    # QR04-N7 竞态守卫（写入前复核，独立短事务读取已提交状态）：
    #   1) KB revision 仍是入队时的值 —— 删除/授权等破坏性变更会递增它；
    #   2) 即将冻结的每个成员仍然存在。
    # 任一不成立就抛稳定码让 job 显式 failed，绝不写出"少了成员"的新版本，也不产生悬空引用。
    async with db.SessionLocal() as probe:
        fresh_revision = await probe.scalar(select(RagKb.revision).where(RagKb.kb_id == job.kb_id))
        present = {document.kb_doc_id for document in await kb.load_documents(probe, job.kb_id)}
    if fresh_revision != job.expected_kb_revision:
        raise KbError("KB_REVISION_CHANGED", "knowledge base changed while the job was running; re-read and enqueue again")
    missing = [snapshot["kb_doc_id"] for snapshot in built.documents if snapshot["kb_doc_id"] not in present]
    if missing:
        raise KbError("KB_DOCUMENT_UNAVAILABLE", "a selected document was removed while the job was running")
    previous = list((await session.scalars(select(RagKbIndexVersion).where(RagKbIndexVersion.kb_id == row.kb_id))).all())
    version_number = max((item.version for item in previous), default=0) + 1
    version = RagKbIndexVersion(
        kb_id=row.kb_id,
        version=version_number,
        tenant_id=job.tenant_id,
        owner=job.requested_by,
        status="active",
        chunking=built.chunking,
        chunking_version=built.chunking_version,
        embedding=built.embedding,
        documents=built.documents,
        chunks=built.chunks,
        index_digest=built.index_digest,
        vector_index=built.vector_index,
        neural_index=built.neural_index,
        reason=f"reindex job {job.id}: {built.chunking_version} + {job.embedding_model}",
    )
    session.add(version)
    retired: list[int] = []
    for item in previous:
        if item.status == "active":
            item.status = "retired"
            retired.append(item.version)
    row.active_version = version_number
    row.revision += 1
    session.add(
        db.Audit(
            actor=job.requested_by,
            auth_method="user",  # 请求时的身份来源；执行是排队后的延迟执行（detail.deferred 如实标注）
            tenant_id=job.tenant_id,
            action="rag.kb.reindex.build",
            object=f"ragkb:{row.kb_id}@{version_number}",
            result="indexed",
            detail={
                "job_id": job.id,
                "deferred": True,
                "from_version": job.from_version,
                "to_version": version_number,
                "index_digest": built.index_digest,
                "chunking_version": built.chunking_version,
                "embedding": built.embedding,
                "chunk_count": len(built.chunks),
                "document_count": len(documents),
                "retired": retired,
            },
        )
    )
    job.status = STATUS_SUCCEEDED
    job.to_version = version_number
    job.finished_at = datetime.now(UTC)
    job.open_key = None
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise KbError("KB_REINDEX_CONFLICT", "knowledge base reindex concurrent version conflict") from None
    return version_number


async def process_next() -> str | None:
    """处理一条 queued 任务；没有可处理任务时返回 None（返回 job id 表示本次已处理）。"""
    async with db.SessionLocal() as session:
        candidate = await session.scalar(
            select(KbReindexJob)
            .where(KbReindexJob.status == STATUS_QUEUED)
            .order_by(KbReindexJob.created_at, KbReindexJob.id)
            .limit(1)
        )
        if candidate is None:
            return None
        claimed = await session.execute(
            update(KbReindexJob)
            .where(KbReindexJob.id == candidate.id, KbReindexJob.status == STATUS_QUEUED)
            .values(status=STATUS_RUNNING, started_at=datetime.now(UTC))
        )
        await session.commit()
        if claimed.rowcount != 1:
            return None  # 被另一个 worker 先 claim：本轮不处理，不产生半写
        job_id = candidate.id
    async with db.SessionLocal() as session:
        job = await session.get(KbReindexJob, job_id, populate_existing=True)
        if job is None or job.status != STATUS_RUNNING:
            return job_id
        try:
            await _build(session, job)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 —— worker 必须如实收口，不能留在 running
            code = exc.code if isinstance(exc, KbError) else type(exc).__name__
            message = str(exc) if isinstance(exc, KbError) else f"{type(exc).__name__}: {exc}"
            log.warning("kb reindex job %s failed: %s: %s", job_id, code, message)
            await _fail(job_id, code, message)
    return job_id


async def process_all(limit: int = 20) -> list[str]:
    """顺序处理队列（手动触发 / 测试用）；最多处理 limit 条，返回处理的 job id。"""
    done: list[str] = []
    for _ in range(max(1, limit)):
        job_id = await process_next()
        if job_id is None:
            break
        done.append(job_id)
    return done


# ---- background worker（照 run_inspector 的启停模式） ----


def poll_interval_s() -> float:
    """RUNTIME_REINDEX_POLL_S（默认 2 秒；非法值回落默认；0 = 不启动 worker）。"""
    raw = os.environ.get("RUNTIME_REINDEX_POLL_S", "")
    try:
        value = float(raw) if raw.strip() else DEFAULT_POLL_S
    except ValueError:
        return DEFAULT_POLL_S
    return value if value > 0 else 0.0


_worker_task: asyncio.Task[None] | None = None
_worker_stop: asyncio.Event | None = None
_worker_loop: asyncio.AbstractEventLoop | None = None


def worker_running() -> bool:
    return _worker_task is not None and not _worker_task.done()


async def _worker_run(stop: asyncio.Event, interval_s: float) -> None:
    while not stop.is_set():
        try:
            await process_next()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 —— 后台任务不能因单次失败退出
            log.warning("kb reindex worker: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_s)
        except TimeoutError:
            pass


async def start_worker(interval_s: float | None = None) -> None:
    """启动重索引 worker；RUNTIME_REINDEX_POLL_S=0 时保持关闭（任务停在 queued，可手动触发）。

    已有 worker 时直接返回——包括同进程内另一个 app 实例/事件循环持有的 worker（不重复启动、也不接管：
    跨事件循环 await 任务会抛 "attached to a different loop"）。
    """
    global _worker_task, _worker_stop, _worker_loop
    if worker_running():
        return
    interval = poll_interval_s() if interval_s is None else interval_s
    if interval <= 0:
        return
    _worker_stop = asyncio.Event()
    _worker_loop = asyncio.get_running_loop()
    _worker_task = asyncio.create_task(_worker_run(_worker_stop, interval), name="kb-reindex-worker")


async def stop_worker() -> None:
    """停止本事件循环持有的 worker；任务属于另一个循环时不动它（由其所有者负责停止）。"""
    global _worker_task, _worker_stop, _worker_loop
    if _worker_loop is not None and _worker_loop is not asyncio.get_running_loop():
        return
    task, stop = _worker_task, _worker_stop
    if stop is not None:
        stop.set()
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    _worker_task = None
    _worker_stop = None
    _worker_loop = None
