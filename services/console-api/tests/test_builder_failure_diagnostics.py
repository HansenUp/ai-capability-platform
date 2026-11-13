"""Upstream failure content is never copied into a human planning receipt."""
import httpx
import pytest

from console_api.builder_failure_diagnostics import unavailable_result


def test_known_code_keeps_only_fixed_explanation():
    private_marker = "synthetic-sensitive-content"
    response = httpx.Response(503, json={"detail": {
        "code": "BUILDER_CONTEXT_EXCEEDED", "message": private_marker,
        "raw_output": private_marker, "token": private_marker,
    }})
    result = unavailable_result(response)
    assert result["failure_code"] == "BUILDER_CONTEXT_EXCEEDED"
    assert "上下文" in result["reason"]
    assert private_marker not in str(result)
    assert set(result) == {"decision", "failure_code", "reason"}


@pytest.mark.parametrize("status,body", [
    (200, {"detail": {"code": "BUILDER_CONTEXT_EXCEEDED"}}),
    (403, {"detail": {"code": "BUILDER_CONTEXT_EXCEEDED"}}),
    (503, {"detail": {"code": "BUILDER_secret-request-token"}}),
    (503, {"detail": {"code": ["BUILDER_CONTEXT_EXCEEDED"]}}),
    (503, ["private-output"]),
    (503, {"detail": "private-output"}),
])
def test_untrusted_failure_shapes_have_generic_receipt(status, body):
    result = unavailable_result(httpx.Response(status, json=body))
    assert result == unavailable_result()
    assert "private-output" not in str(result)
    assert "secret-request-token" not in str(result)


@pytest.mark.parametrize("body", [b"\xff", b"not JSON", b"x" * 65537, b"[" * 2000 + b"]" * 2000])
def test_invalid_or_oversized_body_has_generic_receipt(body):
    assert unavailable_result(httpx.Response(503, content=body)) == unavailable_result()


def test_local_deadline_reason_does_not_adopt_unrelated_upstream_content():
    result = unavailable_result(httpx.Response(200, json={"private": "synthetic-sensitive-content"}),
                                local_code="BUILDER_CONTEXT_TIMEOUT")
    assert result["failure_code"] == "BUILDER_CONTEXT_TIMEOUT"
    assert "没有继续调用" in result["reason"]
    assert "synthetic-sensitive-content" not in str(result)
    assert unavailable_result(local_code="arbitrary-private-message") == unavailable_result()


@pytest.mark.parametrize('code', ['BUILDER_CONTEXT_TIMEOUT', 'BUILDER_PLANNER_TIMEOUT',
                                'BUILDER_RAG_DOCUMENT_AMBIGUOUS', 'BUILDER_PENDING_PROPOSAL_CHANGED',
                                'BUILDER_EXPLICIT_COMMAND_INVALID', 'BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE'])
def test_upstream_cannot_claim_a_local_preinference_or_wall_deadline_failure(code):
    assert unavailable_result(httpx.Response(503, json={'detail': {'code': code}})) == unavailable_result()
    assert unavailable_result(local_code=code)['failure_code'] == code
