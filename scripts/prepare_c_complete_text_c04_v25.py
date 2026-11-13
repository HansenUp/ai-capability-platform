"""Private C04 exact native/compile and full five hypothetical states; no tokenizer/model/API."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--catalog-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    assert not args.out.exists()
    shared = load_module("c_existing_bundle_constructor", ROOT / "scripts/prepare_c_clarify_text_c02_v9.py")
    policy, human = shared.policy, shared.human
    from ai_contract import builder_configuration_roles_v2 as roles

    assert sha(Path(roles.__file__)) == "c85974bf0ba4e4686e106a140c0ac95b5f8ac0ff52e2f9751cd12ee4741ce1a7"
    base = ROOT / "docs/evidence/core-next-8h-c-20261109/complete-text-c04-independent"
    manifest = json.loads((base / "freeze-manifest.json").read_bytes())
    assert (
        sha(base / "input-private.json") == manifest["input_sha256"] == "10ef6e496cc77b9b68e10ba92b937410c1187bd2954397195e5e03402fd67b77"
    )
    assert (
        sha(base / "oracle-private.json")
        == manifest["groundtruth_sha256"]
        == "06eae4fa2d6838fc90bf90e5166fa5e9b8a60566687ff091374799c2c3f01e51"
    )
    original = json.loads((base / "input-private.json").read_bytes())
    oracle = json.loads((base / "oracle-private.json").read_bytes())
    assert sha(args.catalog) == args.catalog_sha256
    catalog = json.loads(args.catalog.read_bytes())
    assert catalog["tenant_id"] == "default" and catalog["user_id"] == "alice"
    assert len(catalog["profiles"]) == 1 and catalog["profiles"][0]["profile_id"] == "local-standalone-generation-v1"
    helper_path = ROOT / "docs/evidence/core-mainline-8h-20261109/tools-intent-a/native-v9/prepare_case_budget_a.py"
    helper = load_module("c_current_private_helper", helper_path)
    bundle = shared.source_bundle([original["message"]], {})
    fields = policy.protocol.human.field_catalog(bundle)["fields"]
    initial = helper.initial_body({"message": original["message"], "history": [], "baseline": None, "capabilities": None}, bundle)
    read = helper.append_hypothetical_result(initial, {"name": "read_current_draft", "arguments": {}}, {"baseline": None})
    args.out.mkdir(mode=0o700)
    audit = {
        "protocol": "c-c04-exact-native-expression-v1",
        "case_id": original["case_id"],
        "field_statuses": {k: v["status"] for k, v in fields.items()},
        "input_sha256": manifest["input_sha256"],
        "oracle_sha256": manifest["groundtruth_sha256"],
        "roles_sha256": sha(Path(roles.__file__)),
        "scope": (
            "Original frozen values; current catalog read earlier; future derived Run scope. "
            "Hypothetical actions selected from oracle are not model semantic evidence."
        ),
        "model_calls": 0,
        "tokenizer_calls": 0,
        "API_calls": 0,
    }
    try:
        record_args = {
            "human_selection": shared.choose(policy.protocol.human.selection_schema(bundle)),
            "tools_source_selection": shared.choose(policy.protocol.human_tools.selection_schema(bundle)),
            "selector_source_selection": shared.choose(policy.protocol.selectors.source_selection_schema(bundle)),
            "execution": "standalone",
            "rag_generation": None,
        }
        recorded = helper.validate_record(read, record_args)
        assert recorded["record"]["tool_field"]["request"] == {"mode": "none"}
        after_record = helper.append_hypothetical_result(read, {"name": "record_requirements", "arguments": record_args}, recorded)
        models = {
            "status": "verified_matches",
            "items": [
                shared.ModelProfile.model_validate({**item, **catalog["metadata"]}).model_dump(mode="json") for item in catalog["profiles"]
            ],
        }
        discovery = helper.append_hypothetical_result(after_record, {"name": "discover_models", "arguments": {}}, models)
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
        assert human.canonical(candidate.draft.model_dump(mode="json")) == human.canonical(expected)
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
        audit.update(status="FULL_NATIVE_COMPILER_EXACT_PASS", exact_full4_digest=human.digest(expected))
        prepared = helper.write_prepared(
            [
                ("initial", initial),
                ("after-read", read),
                ("after-record", after_record),
                ("after-discovery", discovery),
                ("after-candidate", final),
            ],
            args.out,
            repo_root=ROOT,
            classification=helper.CLASSIFICATION,
        )
        audit["prepared"] = prepared
    except Exception as exc:
        audit.update(status="NOT_FULLY_EXPRESSIBLE", failure_class=type(exc).__name__)
        raise
    finally:
        helper._put(args.out / "independent-expression-private.json", json.dumps(audit, ensure_ascii=False, indent=2).encode())
    print(
        json.dumps({"status": audit["status"], "prepared": prepared, "audit_sha256": sha(args.out / "independent-expression-private.json")})
    )


if __name__ == "__main__":
    main()
