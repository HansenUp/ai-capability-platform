"""Dispatch gates only: no fixture, subprocess, browser or model is launched."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def owner(monkeypatch):
    spec = importlib.util.spec_from_file_location("section48_owner_gate_b", ROOT / "scripts/weekly_builder_section48_owner.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []

    def forbidden_spawn(*args, **kwargs):
        calls.append(True)
        pytest.fail("preflight must reject before spawning any process")

    monkeypatch.setattr(module.subprocess, "Popen", forbidden_spawn)
    return module, calls


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, sort_keys=True) + "\n").encode())


@pytest.fixture
def frozen_source(owner, tmp_path, monkeypatch):
    module, calls = owner
    source = tmp_path / "source"
    source.mkdir()
    monkeypatch.setattr(module, "ROOT", source)
    for name in (module.DRIVER, module.HELPER, "scripts/tests/test_section48_tools_fixture_b.py", "frozen-business.py"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"public software fixture only\n")
    playwright = source / "playwright.mjs"
    playwright.write_bytes(b"export default {};\n")
    marker = "docs/evidence/section48-case/original-dispatch-marker.json"
    criteria_path = source / "criteria.json"
    criteria = {
        "case_id": module.CASE,
        "attempts_count": 0,
        "native_budget": 0,
        "marker_path": marker,
        "input_sha256": "a" * 64,
        "oracle_sha256": "b" * 64,
        "input": {"agent_id": "section48-test"},
        "oracle": {"status": "PUBLIC_TEST"},
    }
    write_json(criteria_path, criteria)
    gate_path = source / "environment-gate.json"
    gate = {
        "helper_sha256": module.sha(source / module.HELPER),
        "test_sha256": module.sha(source / "scripts/tests/test_section48_tools_fixture_b.py"),
        "result": {
            "positive": 200,
            "schema_stale": 409,
            "revoked_binding": 403,
            "policy_unavailable": 502,
            "native_calls": 0,
            "run_count": 0,
            "invoke_count": 0,
        },
    }
    write_json(gate_path, gate)
    readiness = {
        "protocol": "section48-independent-real-ui-readiness-v1",
        "case_id": module.CASE,
        "attempts_count": 0,
        "native_budget": 0,
        "driver_path": module.DRIVER,
        "driver_sha256": module.sha(source / module.DRIVER),
        "criteria_path": "criteria.json",
        "criteria_sha256": module.sha(criteria_path),
        "environment_gate_path": "environment-gate.json",
        "environment_gate_sha256": module.sha(gate_path),
        "marker_path": marker,
        "input_sha256": criteria["input_sha256"],
        "oracle_sha256": criteria["oracle_sha256"],
        "source_sha256": {"frozen-business.py": module.sha(source / "frozen-business.py")},
    }
    ready_path = source / "readiness.json"
    write_json(ready_path, readiness)
    evidence = source / "docs/evidence/owner-attempt"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "owner",
            "--execute",
            "--readiness",
            "readiness.json",
            "--evidence",
            str(evidence),
            "--playwright-module",
            str(playwright),
            "--failure-hold-seconds",
            "0",
        ],
    )
    return module, calls, source, readiness, gate, evidence


def test_prepare_is_inert_without_creating_evidence_or_spawning(owner, tmp_path, monkeypatch, capsys):
    module, calls = owner
    evidence = tmp_path / "must-not-exist"
    monkeypatch.setattr(sys, "argv", ["owner", "--evidence", str(evidence)])
    assert module.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {"status": "PREPARED_ONLY", "case_id": module.CASE, "model_budget": 0}
    assert not evidence.exists() and calls == []


def test_changed_driver_rejects_before_first_dispatch(frozen_source):
    module, calls, source, _, _, evidence = frozen_source
    (source / module.DRIVER).write_bytes(b"changed public driver bytes\n")
    with pytest.raises(ValueError, match="frozen section48 gate changed"):
        module.main()
    assert calls == [] and not evidence.exists()


def test_consumed_marker_cannot_be_replayed(frozen_source):
    module, calls, source, readiness, _, evidence = frozen_source
    write_json(source / readiness["marker_path"], {"case_id": module.CASE, "original_dispatch": True})
    with pytest.raises(ValueError, match="frozen section48 gate changed"):
        module.main()
    assert calls == [] and not evidence.exists()


def test_failed_environment_gate_rejects_even_with_matching_current_hash(frozen_source):
    module, calls, source, readiness, gate, evidence = frozen_source
    gate["result"]["policy_unavailable"] = 200
    write_json(source / "environment-gate.json", gate)
    readiness["environment_gate_sha256"] = module.sha(source / "environment-gate.json")
    write_json(source / "readiness.json", readiness)
    with pytest.raises(ValueError, match="frozen section48 gate changed"):
        module.main()
    assert calls == [] and not evidence.exists()


def test_browser_cleanup_receipt_missing_or_false_never_allows_exit_success(owner):
    module, calls = owner
    summary = {
        "case_id": module.CASE,
        "status": "DRIVER_FINISHED",
        "driver_exit_code": 0,
        "services_cleanup": True,
        "private_fixture_resources_removed": True,
        "private_owner_directory_removed": True,
        "cleanup_errors": [],
        "ports_closed": {"url": True, "runtime": True, "console": True},
        "browser_cleanup": {
            "case_id": module.CASE,
            "browser_closed": True,
            "contexts_closed": True,
            "physical_process_exit_verified": True,
        },
    }
    assert module.cleanup_verified(summary) is True
    missing = {key: value for key, value in summary.items() if key != "browser_cleanup"}
    assert module.cleanup_verified(missing) is False
    assert module.cleanup_verified({**summary, "browser_cleanup": None}) is False
    for field in ("browser_closed", "contexts_closed", "physical_process_exit_verified"):
        assert module.cleanup_verified({**summary, "browser_cleanup": {**summary["browser_cleanup"], field: False}}) is False
    assert calls == []


def test_uncached_service_jwt_and_bearer_are_redacted_without_losing_safe_diagnostics(owner):
    module, calls = owner
    known = "public-cached-credential"
    service_jwt = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJzZXJ2aWNlLXN5bnRoZXRpYyJ9.cHVibGljLWR1bW15LXNpZ25hdHVyZQ"
    bearer = "public-uncached-opaque-bearer"
    raw = f"cached={known} temporary_service={service_jwt} Authorization: Bearer {bearer}\nstatus=502"
    safe = module.redact(raw, [known])
    assert all(value not in safe for value in (known, service_jwt, bearer))
    assert all(label in safe for label in ("[redacted-credential]", "[redacted-jwt]", "[redacted-bearer]"))
    assert "status=502" in safe and calls == []


@pytest.mark.parametrize("variant", ["missing", "unknown", "cross_case"])
def test_cleanup_requires_explicit_known_case_and_matching_browser_receipt(owner, variant):
    module, calls = owner
    summary = {
        "case_id": module.CASE,
        "status": "DRIVER_FINISHED",
        "driver_exit_code": 0,
        "services_cleanup": True,
        "private_fixture_resources_removed": True,
        "private_owner_directory_removed": True,
        "cleanup_errors": [],
        "ports_closed": {"url": True, "runtime": True, "console": True},
        "browser_cleanup": {
            "case_id": module.CASE,
            "browser_closed": True,
            "contexts_closed": True,
            "physical_process_exit_verified": True,
        },
    }
    assert module.cleanup_verified(summary) is True
    if variant == "missing":
        summary.pop("case_id")
    elif variant == "unknown":
        summary["case_id"] = "SECTION48-DUAL-ENTRY-UNKNOWN"
        summary["browser_cleanup"]["case_id"] = summary["case_id"]
    else:
        second_case = "SECTION48-DUAL-ENTRY-02"
        assert second_case in module.CASES
        summary["case_id"] = second_case
        assert summary["browser_cleanup"]["case_id"] == module.CASE
    assert module.cleanup_verified(summary) is False and calls == []


def test_unknown_readiness_case_is_rejected_before_directory_or_dispatch(frozen_source):
    module, calls, source, readiness, _, evidence = frozen_source
    readiness["case_id"] = "SECTION48-DUAL-ENTRY-UNKNOWN"
    write_json(source / "readiness.json", readiness)
    with pytest.raises(ValueError, match="unknown section48 frozen case"):
        module.main()
    assert calls == [] and not evidence.exists()
