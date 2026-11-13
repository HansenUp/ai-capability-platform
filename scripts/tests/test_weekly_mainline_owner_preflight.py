"""Owner preflight must not load secrets, write business state or spawn."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("weekly_owner_guard", SCRIPTS / "weekly_builder_product_owner.py")
owner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(owner)


def forbid(*args, **kwargs):
    raise AssertionError("Preflight must not access credentials, network or processes")


@pytest.mark.parametrize("policy", ["bounded-cited-chat-json-v3", "bounded-cited-chat-json-14b-v4"])
def test_owned_native_diagnostics_excludes_foreign_runs_and_redacts(tmp_path, policy):
    evidence = tmp_path / "evidence"
    (evidence / "case").mkdir(parents=True)
    (evidence / "case/live.json").write_text(json.dumps({"run_id": "run_" + "a" * 20, "mount": {"generation": {"policy": policy}}}))
    private = tmp_path / "fixture"
    diagnostic = private / "diagnostic"
    diagnostic.mkdir(parents=True)
    packet = {"target_run_id": "run_" + "a" * 20, "subject": "human:alice", "tenant_id": "default",
              "generation_contract": policy, "native_untrusted_text": "secret-fixture-only"}
    (diagnostic / "builder-failure-owned.json").write_text(json.dumps(packet))
    (diagnostic / "builder-failure-foreign.json").write_text(json.dumps({**packet, "target_run_id": "run_foreign"}))
    result = owner.collect_owned_native_failures(evidence, {"temporary": str(private), "private_diagnostics_dir": str(diagnostic)},
                                                 {"alice": "secret-fixture-only", "metadata": {"expires_at": "synthetic"}}, {})
    assert len(result["files"]) == 1 and result["files"][0]["redacted_by_owner"]
    assert result["business_writes"] == result["model_dispatches"] == 0
    archived = (evidence / "owner-native-failure-evidence/builder-failure-owned.json").read_text()
    assert "secret-fixture-only" not in archived
    assert not (evidence / "owner-native-failure-evidence/builder-failure-foreign.json").exists()
    (evidence / "case/live.json").write_text(json.dumps({"run_id": None}))
    assert owner.collect_owned_native_failures(evidence, {"temporary": str(private), "private_diagnostics_dir": str(diagnostic)},
                                               {}, {}) == {"state": "no_original_target_run", "files": []}


@pytest.fixture(autouse=True)
def no_side_effects(monkeypatch):
    monkeypatch.setattr(owner, "load_model_env", forbid)
    monkeypatch.setattr(owner.subprocess, "Popen", forbid)
    monkeypatch.setattr(owner.subprocess, "run", forbid)
    monkeypatch.setattr(owner.httpx, "Client", forbid)


def test_default_prepare_has_no_side_effects(tmp_path, monkeypatch, capsys):
    path = tmp_path / "not-created"
    monkeypatch.setattr(sys, "argv", ["owner", "--evidence", str(path)])
    assert owner.main() == 0
    assert "PREPARED_ONLY" in capsys.readouterr().out
    assert not path.exists()


def test_real_quality_gate_is_bound_to_source_and_original_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(owner, "ROOT", tmp_path)
    source = tmp_path / "services/runtime/src/runtime/rag/faithfulness_typed_record_v1.py"
    source.parent.mkdir(parents=True)
    source.write_text("software contract fixture; no model")
    directory = tmp_path / "evidence"
    directory.mkdir()
    policy = {"version": "typed-record-canonical-nli-v1", "schema": "local-rag-typed-record-nli-evaluation-v1", "policy_revision": 1}
    policy["policy_digest"] = hashlib.sha256(json.dumps(policy, ensure_ascii=False, sort_keys=True,
                                                       separators=(",", ":")).encode()).hexdigest()
    (directory / "actual-policy-and-locks.json").write_text(json.dumps(policy))
    summary = {"diagnostic_id": "WB26-RAG-TYPED-RECORD-D04", "status": "PASS_DIAGNOSTIC_ONLY", "native_source_cases": 40,
               "policy_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
               "results": [{"expected_pass": i < 5, "actual_pass": i < 5, "verdict_matches": True,
                            "policy_digest": policy["policy_digest"]} for i in range(40)]}
    raw = json.dumps(summary).encode()
    (directory / "summary.json").write_bytes(raw)
    ready = {"quality_gate_summary_sha256": hashlib.sha256(raw).hexdigest()}
    assert owner.verify_typed_quality_gate(directory, ready)["policy_digest"] == policy["policy_digest"]
    source.write_text("changed source")
    with pytest.raises(ValueError, match="source differs"):
        owner.verify_typed_quality_gate(directory, ready)
    source.write_text("software contract fixture; no model")
    summary["results"][5]["actual_pass"] = True
    raw = json.dumps(summary).encode()
    (directory / "summary.json").write_bytes(raw)
    with pytest.raises(ValueError, match="source differs"):
        owner.verify_typed_quality_gate(directory, ready)
    with pytest.raises(ValueError, match="source differs"):
        owner.verify_typed_quality_gate(directory, {"quality_gate_summary_sha256": hashlib.sha256(raw).hexdigest()})


@pytest.mark.parametrize("mode", ["nl-multiturn", "local-rag", "local-rag04", "local-rag05", "version-rollback"])
def test_missing_native_gate_stops_before_secrets(tmp_path, monkeypatch, mode):
    path = tmp_path / "not-created"
    monkeypatch.setattr(sys, "argv", ["owner", "--evidence", str(path), "--execute-" + mode])
    with pytest.raises(ValueError, match="native v9 PASS gate required"):
        owner.main()
    assert not path.exists()


@pytest.mark.parametrize("mode", ["nl-multiturn", "local-rag", "local-rag04", "local-rag05", "version-rollback"])
def test_partial_phase_cannot_start_full_chain(tmp_path, monkeypatch, mode):
    path = tmp_path / "not-created"
    monkeypatch.setattr(sys, "argv", ["owner", "--evidence", str(path), "--execute-" + mode,
                                    "--phase", "plan-save-debug"])
    with pytest.raises(ValueError, match="frozen full phase"):
        owner.main()
    assert not path.exists()


def test_modes_are_exclusive(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["owner", "--evidence", str(tmp_path / "not-created"),
                                    "--execute-local-rag", "--execute-version-rollback"])
    with pytest.raises(SystemExit) as result:
        owner.main()
    assert result.value.code == 2


def test_unknown_preview_parent_collected_readonly_before_cleanup(tmp_path, monkeypatch):
    rid = "run_" + "a" * 24
    case = tmp_path / "case"
    case.mkdir()
    receipt = {"semantic_preview": None, "input": {"semantic_managed_request_v1": {"run_id": rid}}}
    (case / "live.json").write_text(json.dumps({"receipts": [{"body": {"turn": receipt}}],
                                              "untrusted": {"run_id": "../../outside"}}))
    calls = []
    credential = "synthetic-fixture-only"

    class ReadsOnly:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def get(self, url, *, headers):
            calls.append(url)
            assert headers == {"Authorization": "Bearer " + credential}
            return httpx.Response(200, text=json.dumps({"sensitive": credential}))

    monkeypatch.setattr(owner.httpx, "Client", ReadsOnly)
    result = owner.collect_original_run_evidence(tmp_path, {"runtime": "http://127.0.0.1:9012"},
                                                {"alice": credential}, {})
    assert calls == ["http://127.0.0.1:9012/v1/runs/" + rid,
                     "http://127.0.0.1:9012/v1/runs/" + rid + "/events"]
    assert result["business_writes"] == result["model_dispatches"] == 0
    assert result["runs"][0]["run_id"] == rid
    for path in (tmp_path / "owner-readonly-run-evidence").iterdir():
        assert credential not in path.read_text()
    assert all(read["redacted"] for read in result["runs"][0]["reads"])


def test_private_planning_collection_uses_owned_console_instead_of_generic_run(tmp_path, monkeypatch):
    rid = "run_" + "b" * 24
    case = tmp_path / "case"
    case.mkdir()
    packet = {"run_id": rid, "binding": {"phase": "planning", "session_id": "owned-session",
              "turn_id": "owned-turn", "operator_role": "ADMIN",
              "bundle": {"scope": {"tenant_id": "default", "user_id": "alice"}}}}
    (case / "live.json").write_text(json.dumps({"input": {"semantic_managed_request_v1": packet}}))
    calls = []

    class OwnedRead:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def get(self, url, *, headers):
            calls.append(url)
            assert headers["X-Console-User"] == "alice" and headers["X-Console-Tenant"] == "default"
            assert headers["X-AI-User-Token"] == "fixture-only"
            return httpx.Response(200, json={"protocol": "builder-semantic-planning-evidence-v1", "run_id": rid})

    monkeypatch.setattr(owner.httpx, "Client", OwnedRead)
    result = owner.collect_original_run_evidence(
        tmp_path, {"runtime": "http://127.0.0.1:9012", "console": "http://127.0.0.1:9013"},
        {"alice": "fixture-only"}, {},
    )
    assert calls == ["http://127.0.0.1:9013/builder/semantic/sessions/owned-session/turns/owned-turn/runtime-evidence"]
    assert result["business_writes"] == result["model_dispatches"] == 0
    assert result["runs"][0]["reads"][0]["kind"] == "owned-planning"
