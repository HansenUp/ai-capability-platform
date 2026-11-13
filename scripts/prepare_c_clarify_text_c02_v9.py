"""Root/C private hypothetical two-turn budget inputs; no tokenizer/model/API.

The first clarification is not an actual model result. Before a real reply Run,
its complete actual first result/history and fresh model catalog MUST replace
the hypothetical expected-path input and receive a new budget check.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(p) for family in ("services", "packages", "harness-adapters", "mcp-servers") for p in (ROOT / family).glob("*/src")]

from jsonschema import Draft202012Validator  # noqa: E402

from ai_contract import builder_human_sources_v1 as human  # noqa: E402
from console_api.builder_planning_context import ModelProfile  # noqa: E402
from runtime.execution import builder_staged_tool_policy_v9 as policy  # noqa: E402


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def choose(schema):
    return {key: value["const"] if "const" in value else value["enum"][0] for key, value in schema["properties"].items()}


def source_bundle(messages, hypothesis):
    scope = {
        "tenant_id": "future-synthetic",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "future-target",
        "version": "1",
        "session_revision": len(messages),
        "agent_revision": 0,
        "baseline_digest": human.digest(None),
    }
    rows = []
    for index, message in enumerate(messages, 1):
        request = {"request_id": str(index) * 32, "message": message, "expected_revision": 0, "planning_mode": "managed-runtime-v1"}
        rows.append(
            {
                **{key: scope[key] for key in ("tenant_id", "user_id", "session_id", "agent_id", "version")},
                "session_revision": index,
                "turn_id": str(index) * 32,
                "request_id": request["request_id"],
                "message": message,
                "turn_input_digest": human.digest(request),
                "state": "planning" if index == len(messages) else "completed",
                "assistant_result": None if index == len(messages) else deepcopy(hypothesis),
            }
        )
    return human.build_bundle(scope, rows, current_turn_id=rows[-1]["turn_id"], pending_action_id=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    assert not args.out.exists(), "Keep all earlier preparation intact"
    base = ROOT / "docs/evidence/core-next-8h-c-20261109/clarify-text-c02-independent"
    manifest = json.loads((base / "freeze-manifest.json").read_bytes())
    assert (
        sha(base / "input-private.json") == manifest["input_sha256"] == "f8531d9b8a1da91e415dc3249b7f1c38be6f5f1395a977dc4c8d5d1e6f4d80c8"
    )
    assert (
        sha(base / "oracle-private.json")
        == manifest["groundtruth_sha256"]
        == "f8f725cea862bc36505f40cd55e39d3269d5a7c5984fab6bb8ba6a27449b106a"
    )
    original, oracle = json.loads((base / "input-private.json").read_bytes()), json.loads((base / "oracle-private.json").read_bytes())
    assert sha(args.catalog) == args.catalog_sha256
    catalog = json.loads(args.catalog.read_bytes())
    assert catalog["protocol"] == "builder-create-model-profiles-v1" and catalog["tenant_id"] == "default" and catalog["user_id"] == "alice"
    assert len(catalog["profiles"]) == 1 and catalog["profiles"][0]["profile_id"] == "local-standalone-generation-v1"
    model_result = {
        "status": "verified_matches",
        "items": [ModelProfile.model_validate({**item, **catalog["metadata"]}).model_dump(mode="json") for item in catalog["profiles"]],
    }
    helper_path = ROOT / "docs/evidence/core-mainline-8h-20261109/tools-intent-a/native-v9/prepare_case_budget_a.py"
    spec = importlib.util.spec_from_file_location("c_private_case_budget_helper", helper_path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    hypothesis = {
        "protocol": "builder-plan-v1",
        "decision": "clarify",
        "draft": None,
        "question": "希望选择哪种运行方式？",
        "evidence": {"hypothetical_only": True, "actual_model_called": False},
    }
    first_input = {"message": original["initial_message"], "history": [], "baseline": None, "capabilities": None}
    first_bundle = source_bundle([original["initial_message"]], hypothesis)
    first_fields = policy.protocol.human.field_catalog(first_bundle)["fields"]
    assert first_fields["persona"]["status"] == first_fields["config"]["status"] == "unique"
    assert first_fields["execution"]["status"] == "absent", "Missing execution is the independent clarification requirement"
    first = helper.initial_body(first_input, first_bundle)
    first_read = helper.append_hypothetical_result(first, {"name": "read_current_draft", "arguments": {}}, {"baseline": None})
    schema = policy.validation_schema(first_read)
    branch = next(row for row in schema["oneOf"] if row["properties"]["name"]["const"] == "request_clarification")
    reason = branch["properties"]["arguments"]["properties"]["reason_code"]["const"]
    Draft202012Validator(schema).validate(
        {"name": "request_clarification", "arguments": {"question": hypothesis["question"], "reason_code": reason}}
    )
    bundle = source_bundle([original["initial_message"], original["reply_message"]], hypothesis)
    plan_input = {
        "message": original["reply_message"],
        "history": [
            {"role": "user", "content": original["initial_message"]},
            {"role": "assistant", "content": json.dumps(hypothesis, ensure_ascii=False)},
        ],
        "baseline": None,
        "capabilities": None,
    }
    fields = policy.protocol.human.field_catalog(bundle)["fields"]
    assert all(value["status"] == "unique" for value in fields.values())
    initial = helper.initial_body(plan_input, bundle)
    read = helper.append_hypothetical_result(initial, {"name": "read_current_draft", "arguments": {}}, {"baseline": None})
    record_args = {
        "human_selection": choose(policy.protocol.human.selection_schema(bundle)),
        "tools_source_selection": choose(policy.protocol.human_tools.selection_schema(bundle)),
        "selector_source_selection": choose(policy.protocol.selectors.source_selection_schema(bundle)),
        "execution": "standalone",
        "rag_generation": None,
    }
    recorded = helper.validate_record(read, record_args)
    assert recorded["record"]["tool_field"]["request"] == {"mode": "none"}
    after_record = helper.append_hypothetical_result(read, {"name": "record_requirements", "arguments": record_args}, recorded)
    discovery = helper.append_hypothetical_result(after_record, {"name": "discover_models", "arguments": {}}, model_result)
    phase = policy.protocol.phase(discovery)
    refs = phase["schema"]["properties"]["selector_choice_ref"]["enum"]
    assert phase["phase"] == "propose" and len(refs) == 1
    proposal_args = {
        "selection": {
            "requirements_digest": recorded["requirements_digest"],
            "selector_choice_ref": refs[0],
            "tool_selection": {"mode": "none"},
        }
    }
    candidate, proof = helper.compile_hypothetical_candidate(discovery, proposal_args)
    expected = deepcopy(oracle["expected_four_fields"])
    expected["config"] = {
        **deepcopy(catalog["profiles"][0]["config"]),
        **{k: v for k, v in expected["config"].items() if k != "construction"},
    }
    assert human.canonical(candidate.draft.model_dump(mode="json")) == human.canonical(expected), (
        "Never change frozen expected fields to fit compiler"
    )
    final = helper.append_hypothetical_result(
        discovery,
        {"name": "propose_selection", "arguments": proposal_args},
        {
            "candidate": candidate.draft.model_dump(mode="json"),
            "candidate_digest": proof["candidate_digest"],
            "confirmable": False,
            "executes_actions": False,
        },
    )
    args.out.mkdir(mode=0o700)
    first_dir, reply_dir = args.out / "first-turn", args.out / "reply-five"
    first_dir.mkdir(mode=0o700)
    reply_dir.mkdir(mode=0o700)
    first_prepared = helper.write_prepared(
        [("initial", first), ("after-read", first_read)], first_dir, repo_root=ROOT, classification=helper.CLASSIFICATION
    )
    reply_prepared = helper.write_prepared(
        [
            ("initial", initial),
            ("after-read", read),
            ("after-record", after_record),
            ("after-discovery", discovery),
            ("after-candidate", final),
        ],
        reply_dir,
        repo_root=ROOT,
        classification=helper.CLASSIFICATION,
    )
    summary = {
        "protocol": "c-clarify-two-turn-hypothetical-budget-v1",
        "case_id": original["case_id"],
        "input_sha256": manifest["input_sha256"],
        "oracle_sha256": manifest["groundtruth_sha256"],
        "script_sha256": sha(Path(__file__)),
        "catalog_sha256": sha(args.catalog),
        "first_turn": first_prepared,
        "reply": reply_prepared,
        "reply_exact_full4_digest": human.digest(expected),
        "first_required_clarification_semantics": "NOT_EXECUTED_MODEL_RUBRIC",
        "scope": (
            "Prior actual V20 alice catalog is future estimate, NOT current authority. "
            "The complete prior assistant result is hypothetical; actual first response and fresh directory must "
            "rebuild actual reply body and recheck its whole prompt budget before actual reply START."
        ),
        "model_calls": 0,
        "tokenizer_calls": 0,
        "API_calls": 0,
    }
    helper._put(args.out / "preparation-summary-private.json", json.dumps(summary, ensure_ascii=False, indent=2).encode())
    print(
        json.dumps({"first": first_prepared, "reply": reply_prepared, "summary_sha256": sha(args.out / "preparation-summary-private.json")})
    )


if __name__ == "__main__":
    main()
