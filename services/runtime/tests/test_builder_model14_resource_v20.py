"""Tiny physical file proofs and virtual phase clock; no model/tokenizer."""

import hashlib
import threading
from copy import deepcopy

import pytest
from test_builder_local_diagnostics import configured as configured
from test_builder_managed_runs_api import environment as environment
from test_builder_run_failure_diagnostics import admitted

from runtime.execution import builder_model14 as old
from runtime.execution import builder_model14_resource_v20 as b
from runtime.rag import generative_model as engine


def test_new_resource_manifest_preserves_official_assets_and_compute_contract():
    before = old.manifest()
    after = b.manifest()
    assert after["origin_manifest_digest"] == before["manifest_digest"] and after["files"] == before["files"]
    assert after["model_id"] == before["model_id"] and after["revision"] == before["revision"]
    assert after["parameters"] == before["parameters"] | {"timeout_seconds": 360}
    assert b.resource_contract() == b.BUDGET and b.resource_contract_digest() == b.resource_budget_digest()
    value = b.resource_contract()
    value["native_seconds"] = 999
    assert b.resource_contract()["native_seconds"] == 300


@pytest.mark.parametrize("remaining,setup,native,total", [(1800, 60, 300, 360), (200, 60, 175, 200), (40, 40, 15, 40)])
def test_phase_budget_separates_setup_and_inference_but_clamps_total(monkeypatch, remaining, setup, native, total):
    clock = [100.0]
    monkeypatch.setattr(b, "_now", lambda: clock[0])
    budget = b.PhaseBudget(100.0, remaining)
    assert budget.evidence()["setup_budget_seconds"] == setup
    clock[0] = 125.0
    budget.begin_native()
    value = budget.evidence()
    assert value["native_budget_seconds"] == native and value["request_budget_seconds"] == total
    assert value["setup_elapsed_seconds"] == 25
    engine._thread_state.deadline = None


def test_expired_setup_cannot_borrow_native_time_and_cancel_is_not_timeout(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(b, "_now", lambda: clock[0])
    value = b.PhaseBudget(100.0, 1800)
    clock[0] = 161.0
    with pytest.raises(engine.GenerativeModelError) as got:
        value.begin_native()
    assert got.value.code == "RAG_GENERATIVE_TIMEOUT"
    event = threading.Event()
    event.set()
    with pytest.raises(engine.GenerativeModelError) as got:
        b.check_deadline(999, cancel=event)
    assert got.value.code == "RAG_GENERATIVE_CANCELLED"


@pytest.fixture
def tiny(tmp_path, monkeypatch):
    directory = tmp_path / "assets"
    (directory / "engine").mkdir(parents=True)
    files = {}
    for name, content in [("engine/cli", b"controlled-engine"), ("weight.gguf", b"controlled-weight")]:
        (directory / name).write_bytes(content)
        files[name] = {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    spec = {"files": files, "manifest_digest": "a" * 64}
    monkeypatch.setattr(b, "manifest", lambda: deepcopy(spec))
    monkeypatch.setattr(b, "root", lambda: directory)
    yield directory, spec, tmp_path
    engine._thread_state.deadline = None
    engine._thread_state.cancel = None


def test_noarg_verify_ignores_stale_thread_deadline_and_cancel_but_explicit_honors(tiny):
    directory, spec, tmp = tiny
    event = threading.Event()
    event.set()
    engine._thread_state.cancel = event
    engine._thread_state.deadline = -1
    assert b.verify() == spec  # Admission has fresh bounded setup, not prior thread residue.
    with pytest.raises(engine.GenerativeModelError):
        b.verify(deadline=-1, cancel=None)
    with pytest.raises(engine.GenerativeModelError):
        b.verify(cancel=event)
    engine._thread_state.cancel = None
    engine._thread_state.deadline = None
    b.snapshot(directory, tmp / "snapshot", spec, b._now() + 60)
    for name in spec["files"]:
        assert (tmp / "snapshot" / name).read_bytes() == (directory / name).read_bytes()
    (directory / "weight.gguf").write_bytes(b"corrupt-weight!!!")
    with pytest.raises(ValueError):
        b.verify()


def test_snapshot_hash_and_setup_expiry_cannot_fall_back(tiny):
    directory, spec, tmp = tiny
    spec["files"]["weight.gguf"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        b.snapshot(directory, tmp / "bad", spec, b._now() + 60)
    with pytest.raises(engine.GenerativeModelError):
        b.snapshot(directory, tmp / "expired", spec, -1)


def test_private_numeric_failure_requires_actual_owned_v12_scope(environment, configured, monkeypatch):
    import json

    from runtime.execution import builder_local_diagnostics as local
    from runtime.execution import builder_resource_diagnostics_v20 as private
    from runtime.execution import builder_run_failure_diagnostics as owned

    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", "builder-managed-tool-decision-v20")
    packet = admitted(environment, monkeypatch)
    rid = packet["run_id"]
    tenant = environment[2]
    budget = b.PhaseBudget(b._now(), 1800)
    budget.begin_native()
    budget.phase = "native_run"
    spec = b.manifest()
    private.observe(
        budget,
        {
            "planner_manifest_digest": spec["manifest_digest"],
            "model_manifest_digest": spec["manifest_digest"],
            "planner_resource_contract_digest": b.resource_contract_digest(),
            "preflight_input_tokens": 101,
            "prompt": "neverpersist",
        },
    )
    assert private.capture(budget, TimeoutError("private message")) is None

    async def exercise():
        with local.verified_request_scope(tenant_id=tenant, subject="human:alice", scope_id="a" * 64):
            async with owned.owned_run_scope(rid, subject="human:alice", tenant_id=tenant):
                assert private.capture(budget, __import__("asyncio").CancelledError()) is None
                return private.capture(budget, TimeoutError("private message"))

    name = environment[0].portal.call(exercise)
    value = json.loads((configured / name).read_text())
    assert value["run_id"] == rid and value["planning_policy"] == "builder-managed-tool-decision-v20"
    assert value["setup_budget_seconds"] == 60 and value["native_budget_seconds"] == 300 and value["request_budget_seconds"] == 360
    assert value["preflight_input_tokens"] == 101 and value["native_output_available"] is False
    assert value["planner_resource_contract_digest"] == b.resource_contract_digest()
    assert "private message" not in (configured / name).read_text() and "neverpersist" not in (configured / name).read_text()
    assert "raw_output_sha256" not in value and "native_untrusted_text" not in value
    engine._thread_state.deadline = None
