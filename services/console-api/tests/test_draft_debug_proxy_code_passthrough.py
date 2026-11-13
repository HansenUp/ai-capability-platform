"""产品线 /draft-debug 代理必须透传 Runtime 的 {detail, code} 拒绝体，不得吞码或把拒绝变成功。"""

import httpx
import pytest

from console_api import draft_debug_proxy, runtime_client

HEADERS = {
    "X-Console-User": "alice",
    "X-Console-Role": "ADMIN",
    "X-Console-Tenant": "proxy-code-tenant",
    "X-AI-User-Token": "synthetic-current-human",
}


def setup(monkeypatch, handler):
    monkeypatch.setenv("CONSOLE_ENV", "dev")
    monkeypatch.setenv("CONSOLE_DRAFT_DEBUG", "1")
    monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", "p" * 64)
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:8080")

    async def identity(token, op):
        assert token == "synthetic-current-human"  # noqa: S105 - synthetic transport marker, not a credential
        return "human:" + op.user

    monkeypatch.setattr(draft_debug_proxy, "_identity", identity)
    monkeypatch.setattr(draft_debug_proxy, "_transport", httpx.MockTransport(handler))


def reject(status, body):
    def handler(request):
        assert request.url.path == "/v1/draft-debug/attempts"
        return httpx.Response(status, json=body)

    return handler


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (
            403,
            {"detail": "REVOKED: tool binding revoked for ticket.get", "code": "REVOKED"},
            {"detail": "REVOKED: tool binding revoked for ticket.get", "code": "REVOKED"},
        ),
        (
            409,
            {"detail": "SCHEMA_STALE: catalog schema digest changed", "code": "SCHEMA_STALE"},
            {"detail": "SCHEMA_STALE: catalog schema digest changed", "code": "SCHEMA_STALE"},
        ),
        # 上游只给 detail（无 code 字段）时按 "CODE: " 前缀还原，不猜测
        (403, {"detail": "REVOKED: binding no longer authorized"}, {"detail": "REVOKED: binding no longer authorized", "code": "REVOKED"}),
        # 无原因前缀的拒绝也不编造原因码
        (409, {"detail": "attempt already registered"}, {"detail": "attempt already registered"}),
    ],
)
def test_upstream_structured_rejection_is_passed_through(c, monkeypatch, status, body, expected):
    setup(monkeypatch, reject(status, body))
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == status, response.text
    assert response.json() == expected
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("status", "content"),
    [
        (403, b"<html>forbidden</html>"),  # 非 JSON
        (409, b'{"detail": {"code": "REVOKED"}}'),  # 结构化 detail 不是说明文本
        (403, b'{"code": "REVOKED"}'),  # 缺说明
        (409, b'["REVOKED"]'),
        (403, b" " * 2048),  # 空白敌意体
    ],
)
def test_unreadable_upstream_body_falls_back_and_is_marked_unverifiable(c, monkeypatch, status, content):
    def handler(request):
        headers = {"Content-Type": "application/json" if content[:1] in b"{[" else "text/html"}
        return httpx.Response(status, content=content, headers=headers)

    setup(monkeypatch, handler)
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"detail"}
    assert body["detail"].startswith("draft debug request not accepted; inspect authoritative receipt")
    assert draft_debug_proxy.UNVERIFIABLE in body["detail"]


def test_connection_failure_never_becomes_success_or_a_reason_code(c, monkeypatch):
    def handler(request):
        raise httpx.ConnectError("upstream down")

    setup(monkeypatch, handler)
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == 502, response.text
    body = response.json()
    assert set(body) == {"detail"}
    assert "never resend" in body["detail"] and draft_debug_proxy.UNVERIFIABLE in body["detail"]


def test_unmapped_upstream_status_is_502_but_detail_and_code_survive(c, monkeypatch):
    setup(monkeypatch, reject(418, {"detail": "TEAPOT: synthetic", "code": "TEAPOT"}))
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == 502
    assert response.json() == {"detail": "TEAPOT: synthetic", "code": "TEAPOT"}


def test_successful_ledger_read_is_unchanged(c, monkeypatch):
    def handler(request):
        return httpx.Response(200, json={"protocol": "isolated-draft-debug-v1", "active": None, "other_workbench_active": False})

    setup(monkeypatch, handler)
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"protocol": "isolated-draft-debug-v1", "active": None, "other_workbench_active": False}


# ---- C-SEL-15：attempt 回执三字段校验（缺失/矛盾不采纳，绝不默认补齐） ----


def attempt_receipt(**overrides):
    value = {
        "protocol": "isolated-draft-debug-v1",
        "attempt_id": "a" * 36,
        "status": "PREPARED",
        "revision": 1,
        "execution_kind": "draft_debug_run",
        "dispatch_state": "prepared",
        "continuation_available": False,
        "recovery_semantics": "readonly_recovery",
    }
    value.update(overrides)
    return value


def test_attempt_receipt_dispatch_fields_pass_through(c, monkeypatch):
    setup(monkeypatch, lambda request: httpx.Response(200, json=attempt_receipt()))
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["execution_kind"] == "draft_debug_run" and value["dispatch_state"] == "prepared"
    assert value["continuation_available"] is False and value["recovery_semantics"] == "readonly_recovery"


def test_unknown_attempt_receipt_is_labelled_readonly_not_resumable(c, monkeypatch):
    setup(monkeypatch, lambda request: httpx.Response(200, json=attempt_receipt(status="FAILED_UNKNOWN", dispatch_state="unknown")))
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["dispatch_state"] == "unknown" and value["continuation_available"] is False
    assert value["recovery_semantics"] == "readonly_recovery"


@pytest.mark.parametrize(
    "overrides",
    [
        {"continuation_available": True},  # 无租约却声称可续跑
        {"recovery_semantics": "lease_resume"},
        {"execution_kind": "formal_run"},
        {"dispatch_state": "committed"},  # 与持久化 PREPARED 矛盾
        {"dispatch_state": None},
        {"status": "NOT_A_STATUS"},
    ],
)
def test_contradictory_attempt_receipt_fields_are_not_adopted(c, monkeypatch, overrides):
    setup(monkeypatch, lambda request: httpx.Response(200, json=attempt_receipt(**overrides)))
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == 502, response.text
    body = response.json()
    assert body["code"] == "RECEIPT_INCONSISTENT"
    assert body["detail"].startswith("RECEIPT_INCONSISTENT: ")


@pytest.mark.parametrize("dropped", ["execution_kind", "dispatch_state", "continuation_available", "recovery_semantics"])
def test_missing_attempt_receipt_field_is_not_defaulted(c, monkeypatch, dropped):
    value = attempt_receipt()
    value.pop(dropped)
    setup(monkeypatch, lambda request: httpx.Response(200, json=value))
    response = c.get("/draft-debug/attempts", headers=HEADERS)
    assert response.status_code == 502, response.text
    assert response.json()["code"] == "RECEIPT_INCONSISTENT"
