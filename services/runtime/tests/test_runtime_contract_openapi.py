"""Runtime 契约测试（A6 / P0-2.3）：以入库的 docs/api/runtime-openapi.json 为契约，
用 schemathesis 按 OpenAPI 生成请求做属性测试，校验服务不出 5xx、响应符合文档声明的 schema。

- 数据库 / 环境变量由 conftest.py 隔离设置，并已创建发布 demo Agent；
- 普通接口保持开发态身份头；严格/默认关闭的新接口使用完整dev profile与真实RSA签名JWT/JWKS；
- max_examples 较小且 derandomize，保证几秒内跑完且结果可复现。

属性测试曾发现的缺陷（cancel / reject 不存在的 Run 返回 500、since_seq 溢出返回 500）均已修复，
全部接口纳入属性测试；对应的确定性回归用例见 test_messages_and_runs.py。
"""

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import schemathesis
from hypothesis import HealthCheck, settings
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import response_schema_conformance
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth
from runtime.main import app

SPEC = Path(__file__).resolve().parents[3] / "docs" / "api" / "runtime-openapi.json"
HEADERS = {"X-AI-Subject": "human:dev"}

schema = schemathesis.openapi.from_dict(json.loads(SPEC.read_text(encoding="utf-8")))

# 显式声明「依赖未就绪即 503」的 operation：其 503 是产品语义（RAG 候选工厂超时/超限、
# 选型准入依赖不可用），不是未处理异常。属性测试的 not_a_server_error 不容忍任何 5xx，
# 故对这些 operation 只保留 response_schema_conformance（仍校验声明过的 4xx/2xx 形状），
# 并在此处列明理由；新增条目必须同时说明产品侧语义与专门的确定性覆盖。
KNOWN_DEPENDENCY_503 = {
    "GET /v1/builder/rag/candidate-profiles": "RAG 候选工厂依赖本地 RAG/模型；缺省 503 RAG_CANDIDATES_TIMEOUT",
    "GET /v1/builder/rag/candidate-profiles-v2": "同上（v2 契约）",
    "GET /v1/builder/rag/candidate-profiles-v3": "同上（v3 契约）",
    "GET /v1/builder/rag/documents": "RAG 文档清单依赖 synthetic RAG 存储与索引",
    "POST /v1/builder/selected-admission": "选型准入 fresh 复验依赖网关目录/策略服务；不可达即 fail-closed",
    "POST /v1/builder/managed-runs": "受管 Run 依赖受管执行后端（缺省 503 依赖未就绪）",
    "POST /v1/builder/managed-runs/cancel": "同上（取消需受管后端在线）",
    "POST /v1/builder/managed-runs/inspect": "同上（检视需受管后端在线）",
    "POST /v1/builder/managed-definition": "受管定义发布依赖受管后端在线",
}


@pytest.fixture
def strict_runtime_idp(monkeypatch: pytest.MonkeyPatch, client) -> Iterator[IdP]:
    """Only strict/local endpoints request this real signed-user profile; no authentication guard is bypassed."""
    provider = IdP()
    strict = dataclasses.replace(
        auth.settings,
        auth_required=True,
        jwks_url=JWKS_URL,
        jwt_issuer=ISSUER,
        jwt_audience=AUDIENCE,
        runtime_env="dev",
        harness="mock",
        tool_dispatch="local",
        policy_url="http://127.0.0.1:1",
    )
    monkeypatch.setattr(auth, "settings", strict)
    auth.set_transport_for_tests(provider.transport())
    try:
        response = client.get("/v1/approvals", headers=bearer(provider.token({"sub": "contract-approver"})))
        assert response.status_code == 200, response.text
        assert provider.fetches > 0  # The real JWT verifier fetched this fixture's signed-key JWKS.
        yield provider
    finally:
        auth.set_transport_for_tests(None)


@schema.parametrize()
@settings(max_examples=15, deadline=None, derandomize=True, suppress_health_check=list(HealthCheck))
def test_runtime_conforms_to_openapi(case, client, request):
    """对每个接口生成合法请求，检查：无 5xx；文档声明过的状态码其响应体符合 schema。"""
    headers = HEADERS
    path = case.operation.path
    # 依赖型端点的环境开关与身份严格性无关：builder 侧 RAG 候选/文档端点缺省 503，
    # 单独在这里开启（不把整个 /v1/builder 推入 strict 身份分支）。
    env_patch = request.getfixturevalue("monkeypatch")
    if path.startswith(("/v1/rag", "/v1/builder/rag")) or "/candidate-profiles" in path or path.endswith("/rag/documents"):
        env_patch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
        env_patch.setenv("RUNTIME_RAG_NEURAL", "1")
    strict = path.startswith(
        (
            "/v1/approvals",
            "/v1/draft-debug",
            "/v1/local-run-schedules",
            "/v1/resources",
            "/admin/resource-versions",
            "/v1/rag",
            "/v1/quality",
            "/admin/quality",
        )
    ) or path.endswith("/visibility")
    if strict:
        provider = request.getfixturevalue("strict_runtime_idp")
        monkeypatch = request.getfixturevalue("monkeypatch")
        claims = {"sub": "contract-approver"}
        if path.startswith("/v1/draft-debug"):
            monkeypatch.setenv("RUNTIME_DRAFT_DEBUG", "1")
            monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", "contract-only-console-signature-key-32-bytes")
        elif path.startswith("/v1/rag"):
            monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
            monkeypatch.setenv("RUNTIME_RAG_NEURAL", "1")
        elif path.startswith("/v1/local-run-schedules"):
            monkeypatch.setenv("RUNTIME_LOCAL_SCHEDULES", "1")
        elif path.startswith(("/v1/resources", "/admin/resource-versions", "/v1/quality", "/admin/quality")):
            monkeypatch.setenv("RUNTIME_RESOURCE_MOUNTS", "1")
            if path.startswith("/admin/"):
                claims["realm_access"] = {"roles": ["platform-admin"]}
        elif path.startswith("/admin/quality"):
            claims["realm_access"] = {"roles": ["platform-admin"]}
        elif path.endswith("/visibility"):
            monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
            claims["realm_access"] = {"roles": ["platform-admin"]}
        headers = bearer(provider.token(claims))
    operation_key = f"{case.method.upper()} {path}"
    checks = [response_schema_conformance]
    if operation_key not in KNOWN_DEPENDENCY_503:
        checks.insert(0, not_a_server_error)
    case.call_and_validate(app=app, headers=headers, checks=checks)
