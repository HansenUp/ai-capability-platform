"""Malformed upstream quality evidence has a safe user-visible gate result."""

from __future__ import annotations

import uuid

import httpx
import pytest

from console_api import quality_gate, runtime_client


def _report(reference: str, scope: object = "model-free-public-exact-text") -> dict:
    policy = {
        "evaluator_version": "quality-exact-text-v1", "min_items": 1,
        "min_pass_rate": 1.0, "scope": scope,
    }
    return {
        "report_id": reference, "source": "runtime-quality-v1", "status": "COMPLETED",
        "publish_eligible": True, "selected_count": 1, "verified_count": 1,
        "passed_count": 1, "pass_rate": 1.0, "reasons": [], "policy": policy,
        "binding": {
            "tenant_id": "tenant", "agent_id": "agent", "agent_version": "1",
            "config_digest": "a" * 64, "snapshot_digest": "b" * 64,
            "dataset_digest": "c" * 64, "evaluator_version": "quality-exact-text-v1",
            "policy_digest": quality_gate._digest(policy),
        },
    }


async def _evaluate(response: httpx.Response, reference: str) -> dict:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        return response

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runtime_client, "_transport", httpx.MockTransport(respond))
        patch.setattr(runtime_client, "_token", None)
        result = await quality_gate.evaluate(
            "agent", "1", reference, tenant="tenant", user="operator", expected_config_digest="a" * 64,
        )
    assert calls == [("GET", "/admin/quality/reports/" + reference.removeprefix("quality:"))]
    return result


@pytest.mark.parametrize("body", [b"not json", b"null", b"42", b'"invalid"', b'[1, 2]'])
async def test_malformed_upstream_body_becomes_unavailable_without_statistics(body):
    result = await _evaluate(httpx.Response(200, content=body), "quality:" + str(uuid.uuid4()))
    assert result["status"] == "unavailable"
    assert result["reason"] == "formal quality source unavailable"
    assert result["passed_items"] is result["total_items"] is result["pass_rate"] is None


@pytest.mark.parametrize("scope", [[], {}, ["model-free-public-exact-text"]])
async def test_structured_scope_is_blocked_even_with_valid_policy_digest(scope):
    reference = "quality:" + str(uuid.uuid4())
    result = await _evaluate(httpx.Response(200, json=_report(reference, scope)), reference)
    assert result["status"] == "blocked"
    assert result["reason"] == "formal quality policy unsupported"
    assert result["passed_items"] is result["total_items"] is result["pass_rate"] is None


async def test_valid_report_still_passes_through_real_runtime_client():
    reference = "quality:" + str(uuid.uuid4())
    result = await _evaluate(httpx.Response(200, json=_report(reference)), reference)
    assert result["status"] == "passed"
    assert result["total_items"] == result["passed_items"] == 1
