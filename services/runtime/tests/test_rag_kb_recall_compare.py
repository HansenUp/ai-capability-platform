"""F4-1：KB 召回 A/B 对比（POST /v1/rag/kb/kbs/{kb_id}/recall-compare）。

覆盖：
- 同一 query 两套参数（模式/k/阈值/rrf_k）并排真实召回，分数/命中均来自服务端重算
- 跨索引版本对比（v1 vs v2）各自 digest 如实返回，same_version 标注
- 集合差异：overlap（含两侧 rank/score 与 rank_delta）/ only_left / only_right
- 越权、无向量索引、严格模型（空 query / 额外字段）如实拒绝
"""

from __future__ import annotations

import dataclasses
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, rag_documents, rag_kb_v1, rag_validation

CHUNK_A = "合成事实A：产品GW200的保修期为三年，自交付日起计算，维护周期为六个月。"
CHUNK_B = "合成事实B：退款申请必须在购买后30天内提出，周期为15个工作日。"
CHUNK_C = "合成事实C：配送范围覆盖全国，偏远地区额外收取运费。"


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
    app.include_router(rag_documents.router)
    app.include_router(rag_validation.router)
    tenant = "ab-" + uuid4().hex[:12]
    with TestClient(app) as http:
        yield http, provider, tenant
    auth.set_transport_for_tests(None)


def headers(setup, sub="alice", tenant=None):
    _, provider, default_tenant = setup
    return bearer(provider.token({"tenant": tenant or default_tenant, "sub": sub}))


def seeded(setup):
    """一份 KB：三段文档 + v1（256 字符）与 v2（128 字符）两个不可变版本。"""
    http, _, _ = setup
    h = headers(setup)
    r = http.post("/v1/rag/kb/kbs", headers=h, json={
        "request_id": str(uuid4()), "name": "AB 对比知识库",
        "chunking": {"strategy": "char-fixed", "size": 256, "overlap": 16},
    })
    assert r.status_code in (200, 201), r.text
    kb_id = r.json()["kb_id"]
    for name, content in (("policy-a.txt", CHUNK_A), ("policy-b.txt", CHUNK_B), ("policy-c.txt", CHUNK_C)):
        up = http.post(f"/v1/rag/kb/kbs/{kb_id}/documents", headers=h,
                       json={"request_id": str(uuid4()), "filename": name, "content": content, "synthetic": True})
        assert up.status_code in (200, 201), up.text

    def revision() -> int:
        detail = http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=h)
        assert detail.status_code == 200, detail.text
        return detail.json()["revision"]

    def build(size: int) -> dict:
        r = http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=h, json={
            "request_id": str(uuid4()), "expected_kb_revision": revision(), "confirm": True,
            "chunking": {"strategy": "char-fixed", "size": size, "overlap": 8},
        })
        assert r.status_code in (200, 201), r.text
        return r.json()

    return http, h, kb_id, build(256), build(128)


def test_compare_same_version_two_param_sets(setup):
    http, h, kb_id, v1, _v2 = seeded(setup)
    r = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall-compare", headers=h, json={
        "query": "GW200 保修期",
        "left": {"version": v1["version"], "mode": "keyword", "k": 3},
        "right": {"version": v1["version"], "mode": "keyword", "k": 1},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["same_version"] is True and body["same_params"] is False
    left, right = body["left"], body["right"]
    assert left["version"] == right["version"] == v1["version"]
    assert left["index_digest"] == right["index_digest"] == v1["index_digest"]
    assert len(right["results"]) <= 1  # k 真实生效
    assert len(left["results"]) >= len(right["results"])
    diff = body["diff"]
    assert diff["counts"]["left"] == len(left["results"]) and diff["counts"]["right"] == len(right["results"])
    assert diff["counts"]["overlap"] >= 1
    first = diff["overlap"][0]
    assert first["left_rank"] >= 1 and first["right_rank"] >= 1
    assert isinstance(first["left_score"], (int, float)) and isinstance(first["right_score"], (int, float))
    assert first["rank_delta"] == first["left_rank"] - first["right_rank"]
    # only_left 与 overlap 不相交（集合语义）
    only_left_ids = {item["chunk_id"] for item in diff["only_left"]}
    assert not only_left_ids & {item["chunk_id"] for item in diff["overlap"]}


def test_compare_across_versions_reports_both_digests(setup):
    http, h, kb_id, v1, v2 = seeded(setup)
    assert v1["index_digest"] != v2["index_digest"]
    r = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall-compare", headers=h, json={
        "query": "维护周期",
        "left": {"version": v1["version"], "mode": "keyword", "k": 5},
        "right": {"version": v2["version"], "mode": "keyword", "k": 5},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["same_version"] is False
    assert body["left"]["index_digest"] == v1["index_digest"]
    assert body["right"]["index_digest"] == v2["index_digest"]
    assert body["left"]["version"] != body["right"]["version"]
    assert body["diff"]["counts"]["left"] + body["diff"]["counts"]["right"] > 0


def test_compare_vector_vs_keyword_labels_algorithms_honestly(setup):
    """向量/关键词两种模式并排：algorithm 如实标注（合成特征哈希，非预训练语义），差异集合可读。

    注：合成索引默认随版本构建，故"无索引→KB_INDEX_UNAVAILABLE"由 kb.recall 单测覆盖，
    本端点对两侧分别走同一 recall 路径（异常统一 409 透传）。
    """
    http, h, kb_id, v1, _v2 = seeded(setup)
    r = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall-compare", headers=h, json={
        "query": "GW200",
        "left": {"version": v1["version"], "mode": "vector", "k": 3},
        "right": {"version": v1["version"], "mode": "keyword", "k": 3},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["left"]["mode"] == "vector" and body["right"]["mode"] == "keyword"
    assert body["left"]["algorithm"] == {"vector": "signed-feature-hash-cosine-v1"}
    assert "keyword" in body["right"]["algorithm"]
    assert body["diff"]["counts"]["left"] == len(body["left"]["results"])
    assert body["diff"]["counts"]["right"] == len(body["right"]["results"])


def test_compare_guards_tenant_and_strict_model(setup):
    http, h, kb_id, _v1, _v2 = seeded(setup)
    stranger = headers(setup, sub="bob", tenant="other-" + uuid4().hex[:8])
    r = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall-compare", headers=stranger, json={"query": "x", "left": {}, "right": {}})
    assert r.status_code in (403, 404)
    empty = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall-compare", headers=h, json={"query": "", "left": {}, "right": {}})
    assert empty.status_code == 422
    extra = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall-compare", headers=h,
                      json={"query": "x", "left": {"k": 3, "bogus": 1}, "right": {}})
    assert extra.status_code == 422  # extra=forbid：不静默忽略未知字段
