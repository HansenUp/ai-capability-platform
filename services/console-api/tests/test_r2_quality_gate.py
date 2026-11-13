"""Formal quality references are verified, scoped, and never replaced by pass flags."""

from __future__ import annotations

import copy
import uuid

import pytest

from console_api import quality_gate, runtime_client


def payload(reference):
    policy = {"evaluator_version": "quality-exact-text-v1", "min_items": 1, "min_pass_rate": 1.0, "scope": "model-free-public-exact-text"}
    return {
        "report_id": reference,
        "source": "runtime-quality-v1",
        "status": "COMPLETED",
        "publish_eligible": True,
        "selected_count": 1,
        "verified_count": 1,
        "passed_count": 1,
        "pass_rate": 1.0,
        "reasons": [],
        "policy": policy,
        "binding": {
            "tenant_id": "tenant",
            "agent_id": "agent",
            "agent_version": "1",
            "config_digest": "a" * 64,
            "snapshot_digest": "b" * 64,
            "dataset_digest": "c" * 64,
            "evaluator_version": "quality-exact-text-v1",
            "policy_digest": quality_gate._digest(policy),
        },
    }


async def check(monkeypatch, value, reference):
    async def call(method, path, **kwargs):
        assert method == "GET" and path == "/admin/quality/reports/" + reference.removeprefix("quality:")
        assert kwargs == {"user": "operator", "tenant": "tenant", "params": {"tenant_id": "tenant"}}
        return value

    monkeypatch.setattr(runtime_client, "call", call)
    return await quality_gate.evaluate("agent", "1", reference, tenant="tenant", user="operator", expected_config_digest="a" * 64)


async def test_verified_management_summary_passes_without_raw_sample_disclosure(monkeypatch):
    ref = "quality:" + str(uuid.uuid4())
    result = await check(monkeypatch, payload(ref), ref)
    assert result["status"] == "passed" and result["reason"] is None
    assert result["total_items"] == result["passed_items"] == 1 and result["sample_details"] is None


@pytest.mark.parametrize(
    "mutation",
    [
        {"source": "development_flag"},
        {"report_id": "quality:" + str(uuid.uuid4())},
        {"status": "UNKNOWN"},
        {"publish_eligible": False},
        {"publish_eligible": 1},
        {"verified_count": 0},
        {"selected_count": True},
        {"pass_rate": float("nan")},
        {"pass_rate": 10**1000},
        {"binding": {"snapshot_digest": "z" * 64}},
        {"pass_rate": 0.9},
        {"reasons": ["MISSING"]},
        {"binding": {"tenant_id": "foreign"}},
        {"binding": {"config_digest": "d" * 64}},
        {"binding": {"snapshot_digest": None}},
        {"policy": {"min_items": 0}},
        {"policy": {"min_pass_rate": 0.0}},
        {"policy": None},
    ],
)
async def test_malformed_unbound_or_failed_report_never_passes(monkeypatch, mutation):
    ref = "quality:" + str(uuid.uuid4())
    value = copy.deepcopy(payload(ref))
    for key, item in mutation.items():
        if key in {"binding", "policy"} and isinstance(item, dict):
            value[key].update(item)
        else:
            value[key] = item
    result = await check(monkeypatch, value, ref)
    assert result["reason"] and result["status"] != "passed"
    assert result["passed_items"] is None and result["total_items"] is None


@pytest.mark.parametrize(
    "reference", [None, "langfuse:dataset/run", "flag:true", "quality:../secret", "quality:" + str(uuid.uuid4()).upper()]
)
async def test_invalid_reference_does_not_fetch_or_fall_back(monkeypatch, reference):
    async def fail(*args, **kwargs):
        raise AssertionError("must not fetch")

    monkeypatch.setattr(runtime_client, "call", fail)
    result = await quality_gate.evaluate("agent", "1", reference, tenant="tenant", user="operator", expected_config_digest="a" * 64)
    assert result["reason"] and result["status"] != "passed"


async def test_unavailable_source_is_not_zero_or_success(monkeypatch):
    async def fail(*args, **kwargs):
        raise runtime_client.RuntimeSyncError("offline")

    monkeypatch.setattr(runtime_client, "call", fail)
    result = await quality_gate.evaluate(
        "agent", "1", "quality:" + str(uuid.uuid4()), tenant="tenant", user="operator", expected_config_digest="a" * 64
    )
    assert result["status"] == "unavailable" and result["total_items"] is None and result["pass_rate"] is None
