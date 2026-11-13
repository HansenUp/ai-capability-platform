"""单一 Runtime 拒绝透传出口（runtime_denials）的契约与四入口参数化测试。

B2 第 4 次同类修复：Runtime 拒绝的 ``{detail, code}`` 曾由每个 Console 入口各自
转写（builder_quality / builder_execution_preflight_v1 / draft_debug_proxy），
每新增一条产品路径就会再丢一次原因码。本测试锁定单一出口的规则：
- 白名单状态码原样、白名单外归一为 502，``{detail, code}`` 原样透传；
- 形状不可归因 → 调用方显式 502 UNAVAILABLE（可核验），不编造 code；
- 需要保留状态码但没有原因码的入口（draft-debug）显式选择"状态码 + detail"。
"""

import asyncio
import json

import httpx
import pytest

from console_api import builder_execution_preflight_v1 as preflight
from console_api import builder_quality as bridge
from console_api import draft_debug_proxy, runtime_client, runtime_denials

RUNTIME_DENIAL = {"detail": "UNAVAILABLE: policy decision point unavailable", "code": "UNAVAILABLE"}


@pytest.mark.parametrize(
    ("status", "body", "statuses", "expected_status", "expected"),
    [
        # 白名单状态原样 + {detail, code} 原样
        (403, {"detail": "REVOKED: ticket.get revoked", "code": "REVOKED"}, runtime_denials.PASSTHROUGH, 403,
         ("REVOKED: ticket.get revoked", "REVOKED")),
        # PDP 不可用：Runtime 502 带 code，Console 必须保留（本批残留 2）
        (502, RUNTIME_DENIAL, runtime_denials.PASSTHROUGH, 502, (RUNTIME_DENIAL["detail"], "UNAVAILABLE")),
        # 白名单外的状态向上归一为 502，但原因码不丢
        (418, {"detail": "TEAPOT: synthetic", "code": "TEAPOT"}, runtime_denials.PASSTHROUGH, 502,
         ("TEAPOT: synthetic", "TEAPOT")),
        # 缺 code 时按 "CODE: " 前缀还原（与 Runtime error_code 同构），不猜测更细原因
        (409, {"detail": "SCHEMA_STALE: catalog changed"}, runtime_denials.PASSTHROUGH, 409,
         ("SCHEMA_STALE: catalog changed", "SCHEMA_STALE")),
    ],
)
def test_relay_keeps_status_and_reason_code(status, body, statuses, expected_status, expected):
    denial = runtime_denials.relay(httpx.Response(status, json=body), statuses=statuses)
    assert denial is not None
    assert (denial.status_code, denial.detail, denial.code) == (expected_status, *expected)
    assert runtime_denials.render(denial).status_code == expected_status


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403, content=b"<html>broken gateway</html>", headers={"Content-Type": "text/html"}),
        httpx.Response(409, json={"detail": {"code": "REVOKED"}}),
        httpx.Response(403, json={"code": "REVOKED"}),
        httpx.Response(409, json=["REVOKED"]),
        httpx.Response(500, content=b" " * (runtime_denials.MAX_BYTES + 1)),
    ],
)
def test_unattributable_shape_is_not_relayed(response):
    """形状不可归因 → None，调用方必须显式 502 UNAVAILABLE；绝不编造 code。"""
    assert runtime_denials.relay(response) is None


def test_unavailable_exit_is_explicit_and_carries_no_invented_reason():
    denial = runtime_denials.unavailable("runtime trail unreadable")
    assert denial.status_code == 502
    assert runtime_denials.payload(denial) == {"detail": "UNAVAILABLE: runtime trail unreadable", "code": "UNAVAILABLE"}


def test_payload_never_invents_a_missing_code():
    assert runtime_denials.payload(runtime_denials.Denial(409, "attempt already registered")) == {
        "detail": "attempt already registered"
    }


# ---- 四入口参数化：同一 Runtime 拒绝在四个入口语义一致 ----


def test_entry_builder_quality_relays_runtime_502_code(monkeypatch):
    """builder_quality.call：Runtime 502 + code 不再被 'refused or unavailable' 通用文案吞掉。"""
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(lambda request: httpx.Response(502, json=RUNTIME_DENIAL)))
    with pytest.raises(runtime_denials.Denial) as error:
        asyncio.run(bridge.call("/v1/quality/datasets/x/compatibility", "synthetic"))
    assert error.value.status_code == 502
    assert runtime_denials.payload(error.value) == RUNTIME_DENIAL


def test_entry_builder_quality_keeps_status_without_inventing_code(monkeypatch):
    """上游只给状态码/非说明体时保留状态码（403），但不得编造 code。"""
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(lambda request: httpx.Response(403, json={"ok": False})))
    with pytest.raises(runtime_denials.Denial) as error:
        asyncio.run(bridge.call("/v1/runs/run_public", "synthetic"))
    assert error.value.status_code == 403
    assert error.value.code is None


def test_entry_builder_quality_marks_unreadable_response_unverifiable(monkeypatch):
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(lambda request: httpx.Response(200, content=b"<html>")))
    with pytest.raises(runtime_denials.Denial) as error:
        asyncio.run(bridge.call("/v1/runs/run_public", "synthetic"))
    assert error.value.status_code == 502 and error.value.code == "UNAVAILABLE"


@pytest.mark.parametrize(
    ("status", "body", "expected_status", "expected_code"),
    [
        (403, {"detail": "REVOKED: ticket.get revoked", "code": "REVOKED"}, 403, "REVOKED"),
        (502, RUNTIME_DENIAL, 502, "UNAVAILABLE"),
        (409, {"detail": "SCHEMA_STALE: catalog changed", "code": "SCHEMA_STALE"}, 409, "SCHEMA_STALE"),
    ],
)
def test_entry_execution_preflight_relays_reason_codes(status, body, expected_status, expected_code):
    denial = preflight._runtime_denial(httpx.Response(status, json=body))
    assert denial is not None
    assert (denial.status_code, denial.code) == (expected_status, expected_code)
    rendered = preflight._deny_response(denial)
    assert rendered.status_code == expected_status
    assert json.loads(rendered.body) == {"detail": body["detail"], "code": expected_code}


def test_entry_execution_preflight_rejects_detail_without_code():
    """真实 Runtime 线恒带 code；仅 detail（哪怕有 CODE 前缀）按敌意 502 处理。"""
    assert preflight._runtime_denial(httpx.Response(403, json={"detail": "REVOKED: spoofed"})) is None


@pytest.mark.parametrize(
    ("status", "body", "expected_status", "expected"),
    [
        (403, {"detail": "REVOKED: binding no longer authorized", "code": "REVOKED"}, 403,
         {"detail": "REVOKED: binding no longer authorized", "code": "REVOKED"}),
        (409, {"detail": "attempt already registered"}, 409, {"detail": "attempt already registered"}),
        (418, {"detail": "TEAPOT: synthetic", "code": "TEAPOT"}, 502,
         {"detail": "TEAPOT: synthetic", "code": "TEAPOT"}),
    ],
)
def test_entry_draft_debug_relays_reason_codes(status, body, expected_status, expected):
    rejection = draft_debug_proxy.upstream_rejection(httpx.Response(status, json=body))
    assert rejection is not None
    assert rejection.status_code == expected_status
    assert runtime_denials.payload(rejection) == expected


def test_entry_draft_debug_unreadable_body_stays_unverifiable():
    assert draft_debug_proxy.upstream_rejection(httpx.Response(403, content=b"<html>forbidden</html>")) is None
