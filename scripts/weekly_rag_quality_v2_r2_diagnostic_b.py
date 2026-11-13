"""Frozen public V2 NLI/embedding diagnostic. Never creates Runs or changes product state."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "docs/evidence/weekly-builder-20261110/section47-c/rag-quality-v2-r2-diagnostic-frozen.json"
MARKER = ROOT / "docs/evidence/weekly-builder-20261110/section47-c/rag-quality-v2-d02-original-dispatch-marker.json"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        os.chmod(path, 0o600)
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def load_frozen():
    raw = FROZEN.read_bytes()
    value = json.loads(raw)
    if (
        value["protocol"] != "weekly-rag-quality-v2-diagnostic-v1"
        or value["diagnostic_id"] != "WB26-RAG-QUALITY-V2-D02"
        or value["policy_version"] != "cited-claims-nli-v2"
        or value.get("policy_revision") != 2
        or value["attempts_count"] != 0
        or digest(value["cases"]) != value["cases_digest"]
        or (ROOT / value["marker_path"]).resolve() != MARKER.resolve()
        or digest(value["original_rag05_input"]) != value["original_rag05_input_sha256"]
        or value["thresholds"]
        != {
            "entailment_min": 0.8,
            "contradiction_max": 0.1,
            "contradiction_min": 0.5,
            "semantic_relevance_cosine_min": 0.35,
        }
    ):
        raise ValueError("Frozen public diagnostic identity/input/policy differs")
    cases = value["cases"]
    if not 1 <= len(cases) <= 32 or len(cases) != value["native_source_cases"] or len({c["case_id"] for c in cases}) != len(cases):
        raise ValueError("Only the exact independently frozen source cases are executable")
    for case in cases:
        if type(case["expected_pass"]) is not bool or any(type(case[k]) is not str or not case[k] for k in ("source", "query", "answer")):
            raise ValueError("Incomplete frozen executable case")
    for lock in value["model_locks"].values():
        if digest({k: v for k, v in lock.items() if k != "manifest_digest"}) != lock["manifest_digest"]:
            raise ValueError("Frozen public model lock differs")
    if cases[0]["source"] != value["original_rag05_input"]["txt"] or cases[0]["answer"] != "澄湾站点的复核等待期是23天[1]。":
        raise ValueError("Original main source and actual answer must remain unchanged")
    return raw, value


def reconstruct_spans(result, source):
    reconstructed = []
    for premise in result["source_premises"]:
        if premise["offset_unit"] != "unicode-codepoints" or not 0 <= premise["start"] < premise["end"] <= len(source):
            raise ValueError("Source span offsets differ")
        text = source[premise["start"] : premise["end"]]
        if sha(text.encode()) != premise["text_sha256"] or digest(text) != premise["premise_digest"]:
            raise ValueError("Exact original source span cannot be reconstructed")
        reconstructed.append(
            {
                "candidate_id": premise["candidate_id"],
                "start": premise["start"],
                "end": premise["end"],
                "original_authorized_span": text,
                "sha256": sha(text.encode()),
            }
        )
    return reconstructed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--approved-criteria-sha256")
    parser.add_argument("--approved-script-sha256")
    parser.add_argument("--approved-policy-sha256")
    args = parser.parse_args()
    raw, frozen = load_frozen()
    summary = {
        "protocol": "weekly-rag-quality-v2-diagnostic-result-v1",
        "diagnostic_id": frozen["diagnostic_id"],
        "scope": "direct local NLI/embedding evaluation only; no Run/UI/save/capture/report/publish/generation",
        "criteria_sha256": sha(raw),
        "cases_digest": frozen["cases_digest"],
        "script_sha256": sha(Path(__file__).read_bytes()),
        "policy_source_sha256": sha((ROOT / "services/runtime/src/runtime/rag/faithfulness_v2_r2.py").read_bytes()),
        "status": "PREPARED_NOT_EXECUTED",
        "native_source_cases": len(frozen["cases"]),
        "software_only_cases_not_executed": len(frozen["software_only_cases"]),
        "policy_revision": 2,
        "results": [],
        "product_admitted": False,
        "generator_calls": 0,
        "business_writes": 0,
    }
    if not args.execute:
        print(json.dumps(summary))
        return 0
    if (
        args.approved_criteria_sha256 != summary["criteria_sha256"]
        or args.approved_script_sha256 != summary["script_sha256"]
        or args.approved_policy_sha256 != summary["policy_source_sha256"]
        or args.evidence is None
        or args.evidence.exists()
        or MARKER.exists()
    ):
        raise ValueError("Explicit frozen source approval and fresh evidence/dispatch required")
    args.evidence.mkdir(parents=True, mode=0o700)
    (args.evidence / "criteria-original.json").write_bytes(raw)
    os.chmod(args.evidence / "criteria-original.json", 0o600)
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    write_json(
        MARKER,
        {
            "diagnostic_id": frozen["diagnostic_id"],
            "criteria_sha256": sha(raw),
            "script_sha256": summary["script_sha256"],
            "issued_at": time.time(),
        },
    )
    # No .env loading, remote service or generation; only explicitly local model paths.
    os.environ["RUNTIME_RAG_NEURAL"] = "1"
    os.environ["RUNTIME_RAG_FAITHFULNESS"] = "1"
    for relative in ("services/runtime/src", "packages/contract/src"):
        sys.path.insert(0, str(ROOT / relative))
    try:
        from runtime.rag import faithfulness_v2_r2 as policy

        bound = policy.policy(frozen["model_locks"]["semantic"]["manifest_digest"], frozen["policy_version"])
        if (
            bound["model_manifest"] != frozen["model_locks"]["semantic"]
            or bound["relevance_embedding_manifest"] != frozen["model_locks"]["embedding"]
        ):
            raise ValueError("Actual local policy/model identity differs from independent freeze")
        if bound.get("policy_revision") != 2 or bound["thresholds"] != frozen["thresholds"]:
            raise ValueError("Frozen unchanged model thresholds differ")
        write_json(args.evidence / "actual-policy-and-locks.json", bound)
        for index, case in enumerate(frozen["cases"]):
            case_dir = args.evidence / f"{index + 1:02}-{case['case_id']}"
            case_dir.mkdir(mode=0o700)
            write_json(case_dir / "original-input.json", case)
            source = {"text": case["source"], "chunk_sha256": sha(case["source"].encode())}
            result = policy.evaluate(
                case["answer"],
                [source],
                case["query"],
                model_digest=frozen["model_locks"]["semantic"]["manifest_digest"],
                policy_version=frozen["policy_version"],
            )
            # Archive every original verdict before reconstruction or semantic assertions.
            write_json(case_dir / "original-result.json", result)
            spans = reconstruct_spans(result, case["source"])
            write_json(case_dir / "authorized-span-reconstruction.json", spans)
            summary["results"].append(
                {
                    "case_id": case["case_id"],
                    "expected_pass": case["expected_pass"],
                    "actual_pass": result["passed"],
                    "actual_status": result["status"],
                    "reason_codes": result["reason_codes"],
                    "verdict_matches": result["passed"] is case["expected_pass"],
                    "policy_digest": result["policy_digest"],
                    "result_sha256": sha((case_dir / "original-result.json").read_bytes()),
                }
            )
        summary["status"] = (
            "PASS_DIAGNOSTIC_ONLY" if all(r["verdict_matches"] for r in summary["results"]) else "FAIL_ORIGINAL_MODEL_VERDICTS"
        )
        return 0 if summary["status"] == "PASS_DIAGNOSTIC_ONLY" else 2
    except Exception as exc:
        summary.update(status="FAILED_OR_PARTIAL_ORIGINAL_STOPPED", failure_type=type(exc).__name__)
        raise
    finally:
        write_json(args.evidence / "summary.json", summary)


if __name__ == "__main__":
    raise SystemExit(main())
