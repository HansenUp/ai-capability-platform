"""Diagnostic dispatch/archive gates only; every evaluation here is synthetic."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def owner(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rag_v2_diagnostic_b", ROOT / "scripts/weekly_rag_scoped_atomic_diagnostic_b.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    frozen = json.loads((ROOT / "services/runtime/tests/data" / mod.FROZEN.name).read_text())
    marker = tmp_path / "original-marker.json"
    frozen["marker_path"] = str(marker)
    criteria = tmp_path / "criteria.json"
    criteria.write_text(json.dumps(frozen, ensure_ascii=False))
    monkeypatch.setattr(mod, "FROZEN", criteria)
    monkeypatch.setattr(mod, "MARKER", marker)
    return mod, frozen, tmp_path


def args(mod, output):
    return [
        "diagnostic",
        "--execute",
        "--evidence",
        str(output),
        "--approved-criteria-sha256",
        mod.sha(mod.FROZEN.read_bytes()),
        "--approved-script-sha256",
        mod.sha(Path(mod.__file__).read_bytes()),
        "--approved-policy-sha256",
        mod.sha((ROOT / "services/runtime/src/runtime/rag/faithfulness_scoped_atomic_v3.py").read_bytes()),
    ]


def test_default_prepare_does_not_import_model_or_create_output(owner, monkeypatch, capsys):
    mod, _, root = owner
    monkeypatch.setattr(sys, "argv", ["diagnostic", "--evidence", str(root / "unused")])
    monkeypatch.setitem(sys.modules, "runtime.rag.faithfulness_scoped_atomic_v3", None)
    assert mod.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PREPARED_NOT_EXECUTED"
    assert not mod.MARKER.exists() and not (root / "unused").exists()


@pytest.mark.parametrize("fault", ["criteria", "script", "policy", "existing_output", "existing_marker"])
def test_gate_failure_before_any_evaluation(owner, monkeypatch, fault):
    mod, _, root = owner
    output = root / "output"
    argv = args(mod, output)
    if fault in {"criteria", "script", "policy"}:
        argv[argv.index("--approved-" + fault + "-sha256") + 1] = "0" * 64
    elif fault == "existing_output":
        output.mkdir()
    else:
        mod.MARKER.write_text("original consumed marker")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setitem(sys.modules, "runtime.rag.faithfulness_scoped_atomic_v3", None)
    with pytest.raises(ValueError, match="Explicit frozen"):
        mod.main()
    assert not (output / "summary.json").exists()


def test_all_original_verdicts_archived_before_positive_failure_final_verdict(owner, monkeypatch):
    from runtime.rag import faithfulness_scoped_atomic_v3 as policy

    mod, frozen, root = owner
    calls = []
    monkeypatch.setattr(
        policy,
        "policy",
        lambda *a: {
            "model_manifest": frozen["model_locks"]["semantic"],
            "relevance_embedding_manifest": frozen["model_locks"]["embedding"],
            "thresholds": frozen["thresholds"],
            "policy_revision": 1,
        },
    )

    def fake_evaluate(*a, **kw):
        calls.append(a)
        return {
            "passed": False,
            "status": "unknown",
            "reason_codes": ["SYNTHETIC_TEST_ONLY"],
            "policy_digest": "a" * 64,
            "source_premises": [],
        }

    monkeypatch.setattr(policy, "evaluate", fake_evaluate)
    output = root / "output"
    monkeypatch.setattr(sys, "argv", args(mod, output))
    assert mod.main() == 2
    assert len(calls) == 32
    for i, case in enumerate(frozen["cases"]):
        assert [row["text"] for row in calls[i][1]] == case.get("sources", [case["source"]])
        assert calls[i][3] == case.get("expected_answer")
    assert len(list(output.glob("*/original-result.json"))) == 32
    summary = json.loads((output / "summary.json").read_text())
    assert summary["status"] == "FAIL_ORIGINAL_MODEL_VERDICTS"
    assert summary["results"][0]["verdict_matches"] is False
    assert summary["product_admitted"] is False
    assert mod.MARKER.exists()
    with pytest.raises(ValueError):
        mod.main()
    assert len(calls) == 32


def test_original_result_survives_span_validation_failure(owner, monkeypatch):
    from runtime.rag import faithfulness_scoped_atomic_v3 as policy

    mod, frozen, root = owner
    monkeypatch.setattr(
        policy,
        "policy",
        lambda *a: {
            "model_manifest": frozen["model_locks"]["semantic"],
            "relevance_embedding_manifest": frozen["model_locks"]["embedding"],
            "thresholds": frozen["thresholds"],
            "policy_revision": 1,
        },
    )
    monkeypatch.setattr(
        policy,
        "evaluate",
        lambda *a, **k: {
            "passed": True,
            "source_premises": [{"citation_ref": 1, "offset_unit": "unicode-codepoints", "start": 0, "end": 1, "text_sha256": "0" * 64}],
        },
    )
    output = root / "output"
    monkeypatch.setattr(sys, "argv", args(mod, output))
    with pytest.raises(ValueError, match="reconstructed"):
        mod.main()
    assert (output / "01-P47-C-RAG-P01/original-result.json").exists()
    assert json.loads((output / "summary.json").read_text())["status"] == "FAILED_OR_PARTIAL_ORIGINAL_STOPPED"
