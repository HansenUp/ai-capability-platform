"""One explicitly gated public direct-complete diagnostic; no Run or product claim."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "docs/evidence/weekly-builder-20261110/c/public-target-D01-revision2-frozen.json"
MARKER = ROOT / "docs/evidence/weekly-builder-20261110/b/public-target-D01-original-dispatch.json"


def sha(value):
    return hashlib.sha256(value).hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def main():
    from runtime.execution import local_generation as generation
    from runtime.state.db import AgentVersion

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--approved-input-digest")
    parser.add_argument("--approved-frozen-sha256")
    args = parser.parse_args()
    raw = FROZEN.read_bytes()
    frozen = json.loads(raw)
    if frozen["diagnostic_id"] != "WB26-C-PUBLIC-TARGET-D01" or frozen["revision"] != 2 or frozen["model_attempts"] != []:
        raise ValueError("Only the unissued independent public D01 revision2 is accepted")
    digest_keys = ("diagnostic_id", "revision", "persona", "user_input", "expected_final_text", "manifest_digest", "policy")
    if generation._canonical_digest({k: frozen[k] for k in digest_keys}) != frozen["input_digest"]:
        raise ValueError("Independent frozen input digest differs")
    agent = AgentVersion(
        tenant_id="public-diagnostic",
        agent_id="public-target-d01",
        version="1",
        status="draft",
        system_prompt=frozen["persona"],
        model_alias="local-qwen",
        harness="mock",
        config={
            "data_class": "public",
            "tools": [],
            "local_generation": {"policy": frozen["policy"], "model_digest": frozen["manifest_digest"]},
        },
    )
    messages = [{"role": "user", "content": frozen["user_input"]}]
    formatted = "".join(text for _, text in generation.prompt_parts(agent, messages))
    if (
        formatted != frozen["expected_chatml"]
        or sha(formatted.encode()) != frozen["expected_prompt_file_utf8_sha256"]
        or generation._canonical_digest(formatted) != frozen["expected_prompt_text_canonical_digest"]
    ):
        raise ValueError("Independent frozen public prompt differs")
    prepared = {
        "diagnostic_id": frozen["diagnostic_id"],
        "revision": 2,
        "input_digest": frozen["input_digest"],
        "frozen_sha256": sha(raw),
        "status": "PREPARED_NOT_EXECUTED",
        "scope": "direct complete; no Run/service/UI/product",
    }
    if not args.execute:
        print(json.dumps(prepared))
        return 0
    if args.approved_input_digest != frozen["input_digest"] or args.approved_frozen_sha256 != sha(raw):
        raise ValueError("Explicit current frozen input and file approval required")
    if args.evidence.exists() or MARKER.exists():
        raise ValueError("Refusing diagnostic overwrite/retry")
    # Only local inference is enabled. No .env loading, remote client or service.
    os.environ["RUNTIME_LOCAL_GENERATION"] = "1"
    spec = generation.validate(agent)
    args.evidence.mkdir(parents=True, mode=0o700)
    (args.evidence / "frozen-input.json").write_bytes(raw)
    (args.evidence / "public-prompt.txt").write_text(formatted)
    dump(args.evidence / "locked-model.json", spec)
    summary = {
        **prepared,
        "status": "ISSUED_UNKNOWN",
        "native_dispatches": "issued_once_outcome_pending",
        "no_run_created": True,
        "product_accepted": False,
        "actual_receipt_validated": False,
    }
    # Global exclusive marker prevents a new evidence directory from replaying D01.
    with MARKER.open("x") as marker:
        json.dump({**prepared, "evidence": str(args.evidence.resolve())}, marker)
    dump(args.evidence / "dispatch-intent.json", summary)
    try:
        output = asyncio.run(generation.complete(agent, messages))
        # Archive the original answer/evidence before any binding or semantic assertion.
        dump(args.evidence / "original-output.json", output)
        receipt = output.get("execution_receipt")
        generation.validate_execution_receipt(
            receipt,
            formatted=formatted,
            expected_manifest=frozen["manifest_digest"],
            expected_spec=spec,
            output_text=output["text"],
            usage=output,
        )
        summary["actual_receipt_validated"] = True
        summary["native_dispatches"] = 1
        summary["answer_exact"] = output["text"] == frozen["expected_final_text"]
        summary["status"] = "PASS_PUBLIC_BOUNDARY_ONLY" if summary["answer_exact"] else "FAIL_ORIGINAL_ANSWER"
    except Exception as exc:
        summary.update(status="FAIL_OR_UNKNOWN", failure_type=type(exc).__name__, failure_code=getattr(exc, "code", None))
    finally:
        dump(args.evidence / "summary.json", summary)
    print(json.dumps(summary))
    return 0 if summary["status"] == "PASS_PUBLIC_BOUNDARY_ONLY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
