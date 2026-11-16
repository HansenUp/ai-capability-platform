"""KB 质量修复 P1：QR03（子集/追加版本挂载失效）+ QR01（保存预检风险门禁）专用定向回归。

覆盖：wave1（QR03 + QR01）与追加切片 R-4..R-7（父裁定 parent_rulings / B3 addendum1）：
- R-4 / QR01-P5：无快照（或空壳快照）→ 拒绝，不得用请求体 config 顶替
- QR01-P3'：**带有效快照**时缺 data_class/tools 键仍按默认 public+["echo"] 放行
- R-7 / QR01-B4/N8：预算上限与风险判定同源（只取快照），请求体不得抬高
- R-6 / B3-F1：完整性/成员类拒绝必须带稳定 code；/match 不得回落成 KB_UNAUTHORIZED
- R-5 / B3-C2：旧 /v1/rag/validate 的 KB 分派与新入口同源，无快照 fail-closed

约定：隔离 SQLite + 签名合成身份，业务动作走真实端点；断言落在 HTTP 状态 + 稳定 X-KB-Code
+ 拒绝审计 + DB 行字节；不联网、不调用模型；夹具只做初始化。
"""

from __future__ import annotations

import asyncio
import dataclasses
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, rag_documents, rag_kb_v1, rag_validation
from runtime.rag import kb as kb_domain
from runtime.state import db

DOC_A = "合成事实A：产品GW200的保修期为三年，自交付日起计算。"
DOC_B = "合成事实B：退款申请必须在购买后30天内提出，周期为15个工作日。"
DOC_C = "合成事实C：配送范围覆盖全国，偏远地区额外收取运费。"

# 默认“有效快照”：非空的待保存版本 config，不含 data_class/tools → 默认 public + ["echo"]
PUBLIC_SNAPSHOT = {"tools": []}
DEFAULT = object()


@pytest.fixture
def setup(client, monkeypatch):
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
    app.include_router(rag_validation.router)  # R-5: 旧 /v1/rag/validate
    app.include_router(rag_documents.router)  # 只用于证明 legacy 单文档路径未被改动
    tenant = "kbp1-" + uuid4().hex[:10]
    with TestClient(app) as http:
        yield http, provider, tenant
    auth.set_transport_for_tests(None)


def headers(setup, sub="alice", tenant=None):
    _, provider, default_tenant = setup
    return bearer(provider.token({"tenant": tenant or default_tenant, "sub": sub}))


def _run_sync(coro):
    return asyncio.run(coro)


def create_kb(setup):
    http, _, _ = setup
    response = http.post("/v1/rag/kb/kbs", headers=headers(setup), json={"request_id": str(uuid4()), "name": "P1知识库"})
    assert response.status_code == 201, response.text
    return response.json()["kb_id"]


def upload(setup, kb_id, filename, content):
    http, _, _ = setup
    response = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/documents",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "filename": filename, "content": content, "synthetic": True},
    )
    assert response.status_code == 201, response.text
    return response.json()["kb_doc_id"]


def detail(setup, kb_id):
    http, _, _ = setup
    response = http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup))
    assert response.status_code == 200, response.text
    return response.json()


def build(setup, kb_id, document_ids=None):
    http, _, _ = setup
    body = {"request_id": str(uuid4()), "expected_kb_revision": detail(setup, kb_id)["revision"], "confirm": True}
    if document_ids is not None:
        body["document_ids"] = document_ids
    response = http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def version_view(setup, kb_id, version):
    http, _, _ = setup
    return http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/{version}", headers=headers(setup))


def reference_of(setup, kb_id, version=1):
    view = version_view(setup, kb_id, version)
    assert view.status_code == 200, view.text
    return {"kb_id": kb_id, "version": version, "index_digest": view.json()["index_digest"], "top_k": 3}


async def _version_digest(kb_id, version):
    async with db.SessionLocal() as session:
        row = await session.get(kb_domain.RagKbIndexVersion, (kb_id, version), populate_existing=True)
        return row.index_digest


def validate(setup, config, agent=DEFAULT, *, binding=None):
    """POST /v1/rag/kb/validate.

    ``agent``：DEFAULT → 默认有效快照；``None`` → 完全不传该字段（缺失快照反例）；
    其他 dict → 原样作为 ``agent.config`` 发送（``{}`` 即空壳反例）。
    """
    http, _, _ = setup
    body: dict = {"config": config}
    if agent is not DEFAULT:
        if agent is not None or binding is not None:
            snapshot: dict = {"config": agent if agent is not None else {}}
            if binding is not None:
                snapshot["agent_id"], snapshot["version"] = binding
            body["agent"] = snapshot
    else:
        snapshot = {"config": PUBLIC_SNAPSHOT}
        if binding is not None:
            snapshot["agent_id"], snapshot["version"] = binding
        body["agent"] = snapshot
    return http.post("/v1/rag/kb/validate", headers=headers(setup), json=body)


def legacy_validate(setup, config, agent=DEFAULT):
    http, _, _ = setup
    body: dict = {"config": config}
    if agent is DEFAULT:
        body["agent"] = {"config": PUBLIC_SNAPSHOT}
    elif agent is not None:
        body["agent"] = {"config": agent}
    return http.post("/v1/rag/validate", headers=headers(setup), json=body)


def seed_agents(setup, rows):
    tenant = setup[2]

    async def _seed():
        async with db.SessionLocal() as session:
            for agent_id, config, status in rows:
                session.add(
                    db.AgentVersion(
                        agent_id=agent_id,
                        version="1",
                        tenant_id=tenant,
                        harness="mock",
                        model_alias="model_free",
                        system_prompt="synthetic",
                        status=status,
                        config=config,
                        revision=1,
                    )
                )
            await session.commit()

    _run_sync(_seed())


def match_codes(setup, agent_id):
    http, _, _ = setup
    response = http.get("/v1/rag/kb/match", headers=headers(setup), params={"agent_id": agent_id, "agent_version": "1"})
    assert response.status_code == 200, response.text
    return {item["kb_id"]: item for item in response.json()["items"]}


def denials(setup, kb_id):
    async def _rows():
        async with db.SessionLocal() as session:
            rows = list((await session.scalars(select(db.Audit).where(db.Audit.action == "rag.kb.validate_denied"))).all())
            return [row.detail for row in rows if row.detail.get("kb_id") == kb_id]

    return _run_sync(_rows())


# ---- QR03：子集版本在“全库”上下文下必须继续可用 ----


def test_qr03_subset_version_survives_unrelated_library_documents(setup):
    """A/B 两文档、仅选 A 建版本：validate/match/recall 都必须通过；追加 C 后原引用与 digest 不变。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    doc_a = upload(setup, kb_id, "policy.txt", DOC_A * 4)
    upload(setup, kb_id, "faq.md", DOC_B * 4)

    built = build(setup, kb_id, document_ids=[doc_a])
    assert built["document_count"] == 1, built
    reference = reference_of(setup, kb_id, 1)
    digest_before = reference["index_digest"]

    # 1) 保存预检通过（修复前：全库 A+B 交给 verify_version → 409 完整性不匹配）
    accepted = validate(setup, {"synthetic_rag_kb": reference})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["reference"] == reference

    # 2) /match 与预检同源，同样通过
    agent_id = "qr03-clean-" + uuid4().hex[:6]
    seed_agents(setup, [(agent_id, {"tools": []}, "published")])
    assert match_codes(setup, agent_id)[kb_id]["mountable"] is True

    # 3) 召回只使用冻结版本的成员（A），不掺入 B
    recalled = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "保修", "mode": "keyword"})
    assert recalled.status_code == 200, recalled.text
    assert {hit["kb_doc_id"] for hit in recalled.json()["results"]} == {doc_a}
    payload_before = recalled.json()

    # 4) 追加无关文档 C：KB revision 不变（上传不计 revision），原冻结引用与 digest 都不受影响
    revision_before = detail(setup, kb_id)["revision"]
    upload(setup, kb_id, "shipping.md", DOC_C * 4)
    assert detail(setup, kb_id)["revision"] == revision_before
    assert reference_of(setup, kb_id, 1)["index_digest"] == digest_before

    again = validate(setup, {"synthetic_rag_kb": reference})
    assert again.status_code == 200, again.text
    assert again.json()["contract"]["version_fingerprint"] == digest_before
    assert match_codes(setup, agent_id)[kb_id]["mountable"] is True

    recalled_after = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "保修", "mode": "keyword"})
    assert recalled_after.status_code == 200, recalled_after.text
    assert recalled_after.json()["results"] == payload_before["results"]
    assert recalled_after.json()["index_digest"] == payload_before["index_digest"]


def test_qr03_new_version_takes_effect_on_its_own_member_set(setup):
    """新版本按新集合生效；旧版本按既有语义退役（KB_VERSION_RETIRED），digest 不重算。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    doc_a = upload(setup, kb_id, "policy.txt", DOC_A * 4)
    doc_b = upload(setup, kb_id, "faq.md", DOC_B * 4)

    first = build(setup, kb_id, document_ids=[doc_a])
    v1 = reference_of(setup, kb_id, 1)
    assert first["document_count"] == 1

    second = build(setup, kb_id, document_ids=[doc_b])
    assert second["document_count"] == 1 and second["version"] == 2
    v2 = reference_of(setup, kb_id, 2)
    assert v2["index_digest"] != v1["index_digest"]

    accepted = validate(setup, {"synthetic_rag_kb": v2})
    assert accepted.status_code == 200, accepted.text
    hits = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "退款", "mode": "keyword"}).json()["results"]
    assert {hit["kb_doc_id"] for hit in hits} == {doc_b}

    retired = validate(setup, {"synthetic_rag_kb": v1})
    assert retired.status_code == 409, retired.text
    assert retired.headers.get("X-KB-Code") == "KB_VERSION_RETIRED"
    assert _run_sync(_version_digest(kb_id, 1)) == v1["index_digest"]

    http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1/rollback", headers=headers(setup))
    assert validate(setup, {"synthetic_rag_kb": v1}).status_code == 200
    back = validate(setup, {"synthetic_rag_kb": v2})
    assert back.status_code == 409 and back.headers.get("X-KB-Code") == "KB_VERSION_RETIRED"


def test_qr03_member_tamper_drift_and_missing_are_rejected(setup):
    """成员内容篡改 / 摘要漂移 / 成员缺失都必须显式拒绝，并带稳定 code（不重算旧 digest）。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    doc_a = upload(setup, kb_id, "policy.txt", DOC_A * 4)
    upload(setup, kb_id, "faq.md", DOC_B * 4)
    build(setup, kb_id, document_ids=[doc_a])
    reference = reference_of(setup, kb_id, 1)

    async def _mutate(mode):
        async with db.SessionLocal() as session:
            row = await session.get(kb_domain.RagKbDocument, doc_a, populate_existing=True)
            if mode == "content":
                row.content = row.content + "（被篡改）"
            elif mode == "digest":
                row.content_sha256 = "f" * 64
            elif mode == "delete":
                await session.delete(row)
                await session.commit()
                return
            await session.commit()

    _run_sync(_mutate("content"))
    tampered = validate(setup, {"synthetic_rag_kb": reference})
    assert tampered.status_code == 409, tampered.text
    assert tampered.headers.get("X-KB-Code") == "KB_CONTENT_DRIFT"
    assert _run_sync(_version_digest(kb_id, 1)) == reference["index_digest"]
    assert version_view(setup, kb_id, 1).status_code == 409

    _run_sync(_mutate("digest"))
    drifted = validate(setup, {"synthetic_rag_kb": reference})
    assert drifted.status_code == 409, drifted.text
    assert drifted.headers.get("X-KB-Code") == "KB_CONTENT_DRIFT"

    _run_sync(_mutate("delete"))
    missing = validate(setup, {"synthetic_rag_kb": reference})
    assert missing.status_code == 409, missing.text
    assert missing.headers.get("X-KB-Code") == "KB_MEMBER_MISSING"
    assert version_view(setup, kb_id, 1).status_code == 409
    assert _run_sync(_version_digest(kb_id, 1)) == reference["index_digest"]

    codes = [row.get("reason_code") for row in denials(setup, kb_id)]
    assert codes.count("KB_CONTENT_DRIFT") >= 2 and codes.count("KB_MEMBER_MISSING") >= 1


# ---- R-6：/match 不得把完整性拒绝伪装成未授权 ----


def test_r6_match_reports_integrity_code_not_unauthorized(setup):
    """R-6：成员损坏/缺失在 /match 上必须看到完整性 code；无码落地也不得回落 KB_UNAUTHORIZED。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    doc_a = upload(setup, kb_id, "policy.txt", DOC_A * 4)
    upload(setup, kb_id, "faq.md", DOC_B * 4)
    build(setup, kb_id, document_ids=[doc_a])
    agent_id = "r6-clean-" + uuid4().hex[:6]
    seed_agents(setup, [(agent_id, {"tools": []}, "published")])
    assert match_codes(setup, agent_id)[kb_id]["mountable"] is True

    async def _delete_member():
        async with db.SessionLocal() as session:
            row = await session.get(kb_domain.RagKbDocument, doc_a, populate_existing=True)
            await session.delete(row)
            await session.commit()

    _run_sync(_delete_member())
    broken = match_codes(setup, agent_id)[kb_id]
    assert broken["mountable"] is False
    assert broken["reason_code"] == "KB_MEMBER_MISSING"  # 修复前：KB_UNAUTHORIZED（伪装）
    assert broken["reason_code"] != "KB_UNAUTHORIZED"
    assert broken.get("reason")

    # 另一条曾无码的路径：active_version 指向不存在的版本行（load_version 404）→ 稳定 KB_INDEX_NOT_READY
    fresh_kb = create_kb(setup)
    upload(setup, fresh_kb, "only.txt", DOC_C * 4)
    build(setup, fresh_kb)

    async def _dangle():
        async with db.SessionLocal() as session:
            row = await session.get(kb_domain.RagKb, fresh_kb, populate_existing=True)
            row.active_version = 99
            await session.commit()

    _run_sync(_dangle())
    dangling = match_codes(setup, agent_id)[fresh_kb]
    assert dangling["mountable"] is False
    assert dangling["reason_code"] == "KB_INDEX_NOT_READY"


def test_r6_match_neutral_fallback_for_codeless_rejection(setup, monkeypatch):
    """R-6 ②：未携带 code 的异常也不得被 /match 显示成 KB_UNAUTHORIZED（中性 KB_REJECTED）。"""
    kb_id = create_kb(setup)
    upload(setup, kb_id, "policy.txt", DOC_A * 4)
    build(setup, kb_id)
    agent_id = "r6-fallback-" + uuid4().hex[:6]
    seed_agents(setup, [(agent_id, {"tools": []}, "published")])

    async def _codeless(*_args, **_kwargs):
        raise HTTPException(409, "unexpected codeless rejection")

    monkeypatch.setattr(rag_kb_v1, "validate_reference", _codeless)
    item = match_codes(setup, agent_id)[kb_id]
    assert item["mountable"] is False
    assert item["reason_code"] == "KB_REJECTED"
    assert item["reason_code"] != "KB_UNAUTHORIZED"


# ---- R-4 / QR01-P5：无快照或空壳快照必须拒绝 ----


def test_r4_missing_or_hollow_snapshot_is_rejected(setup):
    """R-4/QR01-P5：风险判定只认待保存快照；缺失/空壳 → 拒绝，请求体自报不得顶替。"""
    kb_id = create_kb(setup)
    upload(setup, kb_id, "policy.txt", DOC_A * 4)
    build(setup, kb_id)
    reference = reference_of(setup, kb_id, 1)
    ref_config = {"synthetic_rag_kb": reference}
    baseline = detail(setup, kb_id)
    self_asserted = validate(
        setup, ref_config | {"data_class": "public", "tools": []}, agent=None
    )
    assert self_asserted.status_code == 422, self_asserted.text
    assert self_asserted.headers.get("X-KB-Code") == "KB_AGENT_SNAPSHOT_REQUIRED"

    # 完全没有 agent 字段
    assert validate(setup, ref_config, agent=None).headers.get("X-KB-Code") == "KB_AGENT_SNAPSHOT_REQUIRED"

    # 空壳：config 缺省/为空 dict，且没有可解析绑定
    for hollow in ({}, {"config": {}}):
        http, _, _ = setup
        body = {"config": ref_config, "agent": hollow}
        response = http.post("/v1/rag/kb/validate", headers=headers(setup), json=body)
        assert response.status_code == 422, (hollow, response.text)
        assert response.headers.get("X-KB-Code") == "KB_AGENT_SNAPSHOT_REQUIRED"

    # 伪造对象（单元级，鸭子类型/无 config 属性）→ 快照非法，不得退化为放行
    async def _duck_typed():
        async with db.SessionLocal() as session:
            principal = auth.Principal(subject="human:alice", tenant_id=setup[2])
            with pytest.raises(HTTPException) as caught:
                await kb_domain.validate_reference(session, principal, ref_config, agent=object())
            return caught.value

    unit = _run_sync(_duck_typed())
    assert unit.status_code == 422 and (unit.headers or {}).get("X-KB-Code") == "KB_AGENT_SNAPSHOT_INVALID"

    # 声明了绑定但解析不到版本 → 拒绝
    ghost = validate(setup, ref_config, agent={"tools": []}, binding=("ghost-" + uuid4().hex[:6], "9"))
    assert ghost.status_code == 422 and ghost.headers.get("X-KB-Code") == "KB_AGENT_SNAPSHOT_INVALID"

    # 绑定只给一半 → 拒绝
    half = validate(setup, ref_config, agent={"tools": []}, binding=(None, "1"))
    assert half.status_code == 422

    # N7：每次拒绝恰好一条审计，且零副作用；KB revision/版本数不变
    rows = denials(setup, kb_id)
    assert all(row.get("zero_side_effects") is True for row in rows)
    assert [row.get("reason_code") for row in rows].count("KB_AGENT_SNAPSHOT_REQUIRED") >= 4
    after = detail(setup, kb_id)
    assert after["revision"] == baseline["revision"]
    assert len(after["index_versions"]) == len(baseline["index_versions"]) == 1

    # 审计里能看出“无快照/空壳”与 kb 绑定，便于定位
    assert any(row.get("agent_id") is None for row in rows)


def test_r4_p3_valid_snapshot_keeps_documented_defaults(setup):
    """QR01-P3'：带有效快照时，缺 data_class/tools 键 → 默认 public + ["echo"] 放行，不得视为非法。"""
    kb_id = create_kb(setup)
    upload(setup, kb_id, "policy.txt", DOC_A * 4)
    build(setup, kb_id)
    reference = reference_of(setup, kb_id, 1)
    ref_config = {"synthetic_rag_kb": reference}

    # 有效快照：非空 config，但不含风险键（真实保存时至少含 synthetic_rag_kb）
    assert validate(setup, ref_config, agent={"synthetic_rag_kb": reference}).status_code == 200
    # 显式 public / echo
    assert validate(setup, ref_config, agent={"data_class": "public", "tools": []}).status_code == 200
    assert validate(setup, ref_config, agent={"data_class": "public", "tools": ["echo"]}).status_code == 200

    # N1–N5：拒绝族不放松
    for variant in ("confidential", "Confidential", "PRIVATE", " public ", "internal"):
        response = validate(setup, ref_config, agent={"data_class": variant, "tools": []})
        assert response.status_code == 409, (variant, response.text)
        assert response.headers.get("X-KB-Code") == "KB_RISK_EXCEEDED"
    for falsy in (None, [], {}):
        assert validate(setup, ref_config, agent={"data_class": falsy, "tools": []}).status_code == 409
    assert validate(setup, ref_config, agent={"data_class": "public", "tools": "echo"}).status_code == 409
    assert validate(setup, ref_config, agent={"data_class": "public", "tools": ["echo", "ticket.get"]}).status_code == 409
    extra_tool = validate(setup, ref_config, agent={"data_class": "public", "tools": ["ticket.get"]})
    assert extra_tool.status_code == 409 and extra_tool.headers.get("X-KB-Code") == "KB_RISK_EXCEEDED"


# ---- R-7 / QR01-B4,N8：预算与风险同源；P4：/match 与预检一致 ----


def test_r7_budget_source_and_match_consistency(setup):
    """R-7：预算上限只取快照，请求体不得抬高/影响；P4：/match 与预检同结论。"""
    kb_id = create_kb(setup)
    upload(setup, kb_id, "policy.txt", DOC_A * 4)
    build(setup, kb_id)
    reference = reference_of(setup, kb_id, 1)
    ref_config = {"synthetic_rag_kb": reference}

    # 快照预算=1 + 请求体自报 10**9 → 仍按快照判定（若信任请求体就会 200）
    raised = validate(
        setup,
        ref_config | {"context_metering": {"limits": {"retrieval": 10**9}}},
        agent={"tools": [], "context_metering": {"limits": {"retrieval": 1}}},
    )
    assert raised.status_code == 409, raised.text
    assert raised.headers.get("X-KB-Code") == "KB_BUDGET_EXCEEDED"

    # 请求体自报更小值也不能影响判定（快照无 limits → 默认预算）
    assert validate(setup, ref_config | {"context_metering": {"limits": {"retrieval": 1}}}).status_code == 200

    # P4：/match 与预检对同一 (KB, agent config) 结论一致
    suffix = uuid4().hex[:6]
    clean_id, risky_id, published_id = f"r7-clean-{suffix}", f"r7-risky-{suffix}", f"r7-pub-{suffix}"
    seed_agents(
        setup,
        [
            (clean_id, {"tools": []}, "published"),
            (risky_id, {"data_class": "confidential", "tools": []}, "published"),
            (published_id, {"data_class": "confidential", "tools": []}, "published"),
        ],
    )
    assert match_codes(setup, clean_id)[kb_id]["mountable"] is True
    assert match_codes(setup, risky_id)[kb_id]["reason_code"] == "KB_RISK_EXCEEDED"
    assert validate(setup, ref_config, agent={"tools": []}).status_code == 200
    assert validate(setup, ref_config, agent={"data_class": "confidential", "tools": []}).headers.get("X-KB-Code") == "KB_RISK_EXCEEDED"

    # 伪造：已发布且不可变版本实际 confidential，快照声明 public → 拒绝
    forged = validate(setup, ref_config, agent={"data_class": "public", "tools": []}, binding=(published_id, "1"))
    assert forged.status_code == 409, forged.text
    assert forged.headers.get("X-KB-Code") == "KB_AGENT_SNAPSHOT_MISMATCH"

    honest = validate(setup, ref_config, agent={"data_class": "confidential", "tools": []}, binding=(published_id, "1"))
    assert honest.status_code == 409 and honest.headers.get("X-KB-Code") == "KB_RISK_EXCEEDED"


# ---- R-5 / B3-C2：旧入口 KB 分派同源 ----


def test_r5_legacy_validate_dispatch_is_same_source(setup):
    """R-5：旧 /v1/rag/validate 的 KB 分派与新入口同源（同码）；无快照 fail-closed；单文档路径不变。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    upload(setup, kb_id, "policy.txt", DOC_A * 4)
    build(setup, kb_id)
    reference = reference_of(setup, kb_id, 1)
    risky = {"synthetic_rag_kb": reference, "data_class": "confidential", "tools": ["ticket.get"]}

    legacy = legacy_validate(setup, risky, agent={"data_class": "confidential", "tools": ["ticket.get"]})
    modern = validate(setup, risky, agent={"data_class": "confidential", "tools": ["ticket.get"]})
    assert legacy.status_code == modern.status_code == 409, legacy.text
    assert legacy.headers.get("X-KB-Code") == modern.headers.get("X-KB-Code") == "KB_RISK_EXCEEDED"

    # 无快照：旧入口与新入口同码 fail-closed（修复前旧入口 200）
    legacy_none = legacy_validate(setup, {"synthetic_rag_kb": reference}, agent=None)
    modern_none = validate(setup, {"synthetic_rag_kb": reference}, agent=None)
    assert legacy_none.status_code == 422, legacy_none.text
    assert legacy_none.headers.get("X-KB-Code") == modern_none.headers.get("X-KB-Code") == "KB_AGENT_SNAPSHOT_REQUIRED"

    # 有效公开快照：两侧都放行
    clean = {"synthetic_rag_kb": reference}
    assert legacy_validate(setup, clean).status_code == 200
    assert validate(setup, clean).status_code == 200

    # 拒绝也留同一形态的拒绝审计（旧入口不再静默）
    assert any(row.get("reason_code") == "KB_RISK_EXCEEDED" for row in denials(setup, kb_id))

    # legacy 单文档路径未被改动：无 agent 字段也可通过
    created = http.post(
        "/v1/rag/documents",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "filename": "legacy.txt", "content": DOC_A * 20, "synthetic": True},
    )
    assert created.status_code == 201, created.text
    legacy_ref = {
        "document_id": created.json()["document_id"],
        "version": "1",
        "sha256": created.json()["sha256"],
        "top_k": 1,
    }
    body = {"config": {"synthetic_rag": legacy_ref}}
    single = http.post("/v1/rag/validate", headers=headers(setup), json=body)
    assert single.status_code == 200, single.text
    assert single.json()["protocol"] == "synthetic-rag-v1"


# ---- QR04（策略 a）：被版本引用的成员默认拒绝删除 ----

REFERENCED = "KB_DOCUMENT_REFERENCED"


def delete_doc(setup, kb_id, kb_doc_id, headers_override=None):
    http, _, _ = setup
    return http.delete(f"/v1/rag/kb/kbs/{kb_id}/documents/{kb_doc_id}", headers=headers_override or headers(setup))


def doc_ids(setup, kb_id, headers_override=None):
    http, _, _ = setup
    response = http.get(f"/v1/rag/kb/kbs/{kb_id}/documents", headers=headers_override or headers(setup))
    if response.status_code != 200:
        return set()
    return {item["kb_doc_id"] for item in response.json()["items"]}


def removal_audits(setup, kb_id):
    async def _rows():
        async with db.SessionLocal() as session:
            rows = list((await session.scalars(select(db.Audit).where(db.Audit.action == "rag.kb.document.remove"))).all())
            return [row for row in rows if row.object == f"ragkb:{kb_id}"]

    return _run_sync(_rows())


async def _read_job(job_id):
    from runtime.rag import kb_reindex

    async with db.SessionLocal() as session:
        return await session.get(kb_reindex.KbReindexJob, job_id, populate_existing=True)


def test_qr04_b1_b2_referenced_member_is_refused_and_version_stays_reproducible(setup):
    """QR04-B1/N1/N2/N8/P3：被引用成员删除 → 409 + 稳定码 + 版本清单 + 引导；旧版本仍可复现。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    upload(setup, kb_id, "policy.txt", DOC_A * 4)
    doc_b = upload(setup, kb_id, "faq.md", DOC_B * 4)
    build(setup, kb_id)  # v1 全库 {A,B}
    reference = reference_of(setup, kb_id, 1)
    before_recall = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "保修", "mode": "keyword"}
    ).json()

    refused = delete_doc(setup, kb_id, doc_b)
    assert refused.status_code == 409, refused.text
    assert refused.headers.get("X-KB-Code") == REFERENCED
    # I-Q-01（真实后端验收发现）：拒绝体为**结构化 JSON 对象**（字段在顶层），
    # 不得经 HTTPException 的 str(detail)+code=CONFLICT 路径。
    body = refused.json()
    assert body["code"] == REFERENCED
    assert body["kb_id"] == kb_id and body["kb_doc_id"] == doc_b
    assert body["referenced_versions"] == [{"version": 1, "status": "active"}]
    assert "new index version" in body["action"]  # 可操作说明
    assert body["message"]

    # 行未被删除（E5），且第二次同样 409（QR04-N2：不变成 404、也不变成成功）
    assert doc_b in doc_ids(setup, kb_id)
    again = delete_doc(setup, kb_id, doc_b)
    assert again.status_code == 409 and again.headers.get("X-KB-Code") == REFERENCED

    # 每次拒绝一条审计、零副作用（N8）
    denied = [row for row in removal_audits(setup, kb_id) if row.result == "denied"]
    assert len(denied) == 2
    assert all(row.detail.get("zero_side_effects") is True for row in denied)
    assert all(row.detail.get("reason_code") == REFERENCED for row in denied)

    # QR04-B2/P3：旧版本仍可复现（修复前：删除成功后 detail/rollback 均 409）
    assert version_view(setup, kb_id, 1).status_code == 200
    assert _run_sync(_version_digest(kb_id, 1)) == reference["index_digest"]
    rolled = http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1/rollback", headers=headers(setup))
    assert rolled.status_code == 200, rolled.text
    after_recall = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "保修", "mode": "keyword"}
    ).json()
    assert after_recall["results"] == before_recall["results"]
    assert after_recall["index_digest"] == before_recall["index_digest"]


def test_qr04_p1_p2_n3_unreferenced_documents_are_really_deleted(setup):
    """QR04-P1/P2/N3：未被任何版本引用的文档正常物理删除（真删行，无软删除）。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    doc_a = upload(setup, kb_id, "policy.txt", DOC_A * 4)
    doc_b = upload(setup, kb_id, "faq.md", DOC_B * 4)
    build(setup, kb_id, document_ids=[doc_a])  # 子集建版：只有 A 进入成员集
    revision_before = detail(setup, kb_id)["revision"]

    removed = delete_doc(setup, kb_id, doc_b)
    assert removed.status_code == 200, removed.text
    assert removed.json()["removed"] is True
    assert removed.json()["revision"] == revision_before + 1  # 输入集合变化 → revision 前进
    assert doc_b not in doc_ids(setup, kb_id)

    # E5：行真的消失（不是软删除/标记位）
    async def _row_exists():
        async with db.SessionLocal() as session:
            return await session.get(kb_domain.RagKbDocument, doc_b, populate_existing=True)

    assert _run_sync(_row_exists()) is None

    # 版本仍只含 A，详情/回滚正常（成员仍在）
    version = version_view(setup, kb_id, 1)
    assert version.status_code == 200
    assert {snapshot["kb_doc_id"] for snapshot in version.json()["documents"]} == {doc_a}
    assert http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1/rollback", headers=headers(setup)).status_code == 200

    # 上传后未进任何版本的新文档同样可删（P1）
    doc_c = upload(setup, kb_id, "shipping.md", DOC_C * 4)
    assert delete_doc(setup, kb_id, doc_c).status_code == 200


def test_qr04_n4_n5_authorization_unchanged(setup):
    """QR04-N4/N5：跨 KB 404、非 owner（仅消费授权）404；删除权不随授权扩散。"""
    http, _, _ = setup
    keep_id = create_kb(setup)
    other_id = create_kb(setup)
    doc_keep = upload(setup, keep_id, "policy.txt", DOC_A * 4)
    doc_other = upload(setup, other_id, "faq.md", DOC_B * 4)
    build(setup, keep_id, document_ids=[doc_keep])
    build(setup, other_id, document_ids=[doc_other])

    # 用 keep_id 的路径删 other 的文档 → 404（不泄露存在性）
    assert delete_doc(setup, keep_id, doc_other).status_code == 404

    # bob 被授权消费 keep_id，但没有删除权 → 404
    granted = http.put(
        f"/v1/rag/kb/kbs/{keep_id}/access",
        headers=headers(setup),
        json={"active": True, "subjects": ["human:alice", "human:bob"], "groups": [], "roles": []},
    )
    assert granted.status_code == 200, granted.text
    bob = headers(setup, sub="bob")
    assert http.get(f"/v1/rag/kb/kbs/{keep_id}", headers=bob).status_code == 200  # 可读
    assert delete_doc(setup, keep_id, doc_keep, headers_override=bob).status_code == 404  # 不可删
    assert doc_keep in doc_ids(setup, keep_id)


def test_qr04_n6_revocation_still_blocks_retained_history(setup):
    """QR04-N6：保留历史不绕过撤权——active=false / subjects=[] 后 detail/recall/validate/match 全拒。"""
    http, _, _ = setup
    kb_id = create_kb(setup)
    doc_a = upload(setup, kb_id, "policy.txt", DOC_A * 4)
    upload(setup, kb_id, "faq.md", DOC_B * 4)
    build(setup, kb_id)
    reference = reference_of(setup, kb_id, 1)
    agent_id = "qr04-revoke-" + uuid4().hex[:6]
    seed_agents(setup, [(agent_id, {"tools": []}, "published")])
    assert match_codes(setup, agent_id)[kb_id]["mountable"] is True
    assert validate(setup, {"synthetic_rag_kb": reference}).status_code == 200

    # 先经历一次“拒绝删除”，再撤权；保留的历史不得继续可读
    assert delete_doc(setup, kb_id, doc_a).status_code == 409
    revoked = http.put(
        f"/v1/rag/kb/kbs/{kb_id}/access",
        headers=headers(setup),
        json={"active": False, "subjects": [], "groups": [], "roles": []},
    )
    assert revoked.status_code == 200, revoked.text

    assert http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup)).status_code == 404
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).status_code == 404
    assert http.post(f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "保修"}).status_code == 404
    denied = validate(setup, {"synthetic_rag_kb": reference})
    assert denied.status_code == 403 and denied.headers.get("X-KB-Code") == "KB_UNAUTHORIZED"
    item = match_codes(setup, agent_id)[kb_id]
    assert item["mountable"] is False and item["reason_code"] == "KB_UNAUTHORIZED"


def test_qr04_n7_reindex_race_fails_instead_of_freezing_a_shrunken_set(setup, monkeypatch):
    """QR04-N7：入队后被删的 job 显式失败，绝不写出悬空/缩小成员集的新版本。"""
    from runtime.rag import kb_reindex

    http, _, _ = setup
    kb_id = create_kb(setup)
    doc_a = upload(setup, kb_id, "policy.txt", DOC_A * 4)
    upload(setup, kb_id, "faq.md", DOC_B * 4)
    build(setup, kb_id, document_ids=[doc_a])
    revision = detail(setup, kb_id)["revision"]

    # ① 入队后删除“未被任何版本引用”的文档（策略允许）→ revision 前进 → job 必须显式失败
    queued = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/reindex-jobs",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": True},
    )
    assert queued.status_code == 202, queued.text
    job_id = queued.json()["job_id"]
    doc_b = next(iter(doc_ids(setup, kb_id) - {doc_a}))
    assert delete_doc(setup, kb_id, doc_b).status_code == 200

    _run_sync(kb_reindex.process_all())
    job = _run_sync(_read_job(job_id))
    assert job.status == kb_reindex.STATUS_FAILED
    assert "KB_REVISION_CHANGED" in (job.error or "")
    versions = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup)).json()["items"]
    assert [item["version"] for item in versions] == [1]  # 未产生新版本

    # ② 成员选取后、写入前被外部删除（monkeypatch 注入竞态窗口）→ job 以 KB_DOCUMENT_UNAVAILABLE 失败
    kb2 = create_kb(setup)
    a2 = upload(setup, kb2, "policy.txt", DOC_A * 4)
    b2 = upload(setup, kb2, "faq.md", DOC_B * 4)
    revision2 = detail(setup, kb2)["revision"]
    queued2 = http.post(
        f"/v1/rag/kb/kbs/{kb2}/reindex-jobs",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_kb_revision": revision2, "confirm": True},
    )
    assert queued2.status_code == 202, queued2.text
    job2_id = queued2.json()["job_id"]

    real_load = kb_reindex.kb.load_documents
    calls = {"n": 0}

    async def _vanishing(session, target_kb_id):
        documents = await real_load(session, target_kb_id)
        if target_kb_id == kb2:
            calls["n"] += 1
            # 第一次调用是 _build 的成员选取；此后的“写入前复核”已看不到 b2（模拟外部删除已提交）
            if calls["n"] > 1:
                return [document for document in documents if document.kb_doc_id != b2]
        return documents

    monkeypatch.setattr(kb_reindex.kb, "load_documents", _vanishing)
    _run_sync(kb_reindex.process_all())
    job2 = _run_sync(_read_job(job2_id))
    assert job2.status == kb_reindex.STATUS_FAILED
    assert "KB_DOCUMENT_UNAVAILABLE" in (job2.error or "")
    assert http.get(f"/v1/rag/kb/kbs/{kb2}/index-versions", headers=headers(setup)).json()["items"] == []
    assert {a2, b2} <= doc_ids(setup, kb2)  # 文档仍在，未被 job 删改
