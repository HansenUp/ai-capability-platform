"""Root/C private hypothetical full prompt preparation; no model/tokenizer or workflow writes."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(p) for family in ("services", "packages", "harness-adapters", "mcp-servers") for p in (ROOT / family).glob("*/src")]
from console_api.builder_planning_context import ModelProfile  # noqa: E402
from runtime.execution import builder_staged_intent_v4 as staged  # noqa: E402
from runtime.execution import builder_staged_tool_policy_v5 as policy  # noqa: E402


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write(path, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    path.write_bytes(raw)
    path.chmod(0o600)
    assert path.read_bytes() == raw
    return sha(raw)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--catalog", type=Path, required=True)
    ap.add_argument("--catalog-sha256", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    assert not args.out.exists(), "Preserve prior preparation; choose unique output directory"
    raw = args.catalog.read_bytes()
    assert sha(raw) == args.catalog_sha256
    catalog = json.loads(raw)
    assert catalog["protocol"] == "builder-create-model-profiles-v1"
    assert catalog["tenant_id"] == "default" and catalog["user_id"] == "alice"
    assert catalog["complete"] is False and catalog["selection_is_execution_permission"] is False
    assert catalog["available"] is True and len(catalog["profiles"]) == 1
    models = {
        "status": "verified_matches",
        "items": [ModelProfile.model_validate({**item, **catalog["metadata"]}).model_dump(mode="json") for item in catalog["profiles"]],
    }
    case_root = ROOT / "docs/evidence/product-mainline-c-20261109/builder-text-c05-independent"
    frozen = case_root / "input-private.json"
    oracle_path = case_root / "oracle-private.json"
    assert sha(frozen.read_bytes()) == "0b002a655e0bb19b00775002143adff115c3dffd514c4e97776890a89404cd86"
    assert sha(oracle_path.read_bytes()) == "2facfe05437e717fe70b84b9eadbac99e8b006d0c8f15ebfb38894aa07073b52"
    scenario, oracle = json.loads(frozen.read_bytes()), json.loads(oracle_path.read_bytes())
    original = {key: deepcopy(scenario[key]) for key in ("message", "history", "baseline", "capabilities")}
    assert scenario["case_id"] == oracle["case_id"] == "BUILDER-TEXT-C05"
    scopes = staged.source_intent_scopes(original)
    assert all(scopes[k]["status"] == "unique" for k in ["persona_scope", "execution_scope", "config_scope"])
    assert scopes["execution_scope"]["execution"] == "standalone"
    role = staged.persona_role_scope(original)
    assert role["status"] == "unique", "Original explicit persona is not uniquely constrained; preserve case and stop preparation"
    literals = staged.literal_catalog(original)
    # Syntactic extraction only for the hypothetical correct-oracle path. Never model-output repair.
    quoted = original["message"].split("“")[1].split("”")[0]
    assert quoted == oracle["expected_four_fields"]["system_prompt"]
    persona = [v for v in literals if v["text"] == quoted and v["kind"] != "config_assignment"]
    assignment = [v for v in literals if v["kind"] == "config_assignment"]
    assert len(persona) == len(assignment) == 1
    native = {
        "protocol": "builder-staged-native-requirements-v4",
        "execution": "standalone",
        "rag_generation": None,
        "persona_ref": persona[0]["literal_ref"],
        "config_merge_ref": assignment[0]["literal_ref"],
    }
    assert native["persona_ref"] == role["persona_ref"]
    schema = staged.requirements_schema(original)
    assert schema["$defs"]["staged_persona_ref"]["enum"] == [native["persona_ref"]]
    assert schema["$defs"]["staged_config_merge_ref"]["enum"] == [native["config_merge_ref"]]
    validator = Draft202012Validator(schema)
    assert validator.is_valid(native)
    assert not validator.is_valid({**native, "execution": "chat"})
    assert not validator.is_valid({**native, "config_merge_ref": None})
    assert not validator.is_valid({**native, "persona_ref": None})
    record = staged.record_requirements(native, original)
    observations, trajectory, states = [], [], []
    args.out.mkdir(parents=True, mode=0o700)
    pins = policy.native_protocol_pins()

    def state(name):
        body = policy.build_input(
            original,
            observations,
            step=len(observations),
            remaining_tokens=24000,
            remaining_seconds=1800,
            remaining_native_calls=8 - len(observations),
            trajectory=trajectory,
        )
        prompt = policy.prompt(body)
        prefix = str(len(states)) + "-" + name
        body_name, prompt_name = prefix + "-body.json", prefix + "-prompt.txt"
        hashes = {body_name: write(args.out / body_name, body.model_dump(mode="json"))}
        path = args.out / prompt_name
        path.write_bytes(prompt.encode())
        path.chmod(0o600)
        assert path.read_bytes() == prompt.encode()
        hashes[prompt_name] = sha(path.read_bytes())
        hashes[prefix + "-validation-schema.json"] = write(args.out / (prefix + "-validation-schema.json"), policy.validation_schema(body))
        hashes[prefix + "-sampling-schema.json"] = write(args.out / (prefix + "-sampling-schema.json"), policy.sampling_schema(body))
        states.append({"name": name, "files": hashes, "prompt": str(path.resolve()), "expected_pins": pins})

    def pair(name, arguments, result):
        index = len(trajectory)
        observations.append({"tool_name": name, "result": deepcopy(result)})
        trajectory.append(
            {
                "call_id": f"{index + 1:032x}",
                "tool_name": name,
                "arguments": deepcopy(arguments),
                "result": deepcopy(result),
                "request_seq": 6 + 7 * index,
                "result_seq": 10 + 7 * index,
            }
        )

    state("read")
    first_schema = json.loads((args.out / "0-read-validation-schema.json").read_text())
    assert "refuse_request" not in json.dumps(first_schema)
    assert "read_current_draft" in json.dumps(first_schema)
    pair("read_current_draft", {}, {"baseline": None})
    state("record")
    middle_schema = json.loads((args.out / "1-record-validation-schema.json").read_text())
    assert "refuse_request" in json.dumps(middle_schema)
    assert "request_clarification" in json.dumps(middle_schema)
    pair("record_requirements", {"requirements": native}, record)
    state("discover")
    pair("discover_models", {}, models)
    requirements = staged.requirements_from_observations(original, observations)
    refs = staged.reference_catalog(requirements, original, staged.resource_observations(observations))
    assert refs["status"] == "selectable" and len(refs["items"]) == 1
    selection = {
        "protocol": "builder-staged-selection-v1",
        "requirements_digest": refs["requirements_digest"],
        "catalog_digest": refs["catalog_digest"],
        "reference": refs["items"][0]["reference"],
    }
    state("propose")
    plan, evidence = staged.compile_proposal_tool({"selection": selection}, original, observations)
    expected = deepcopy(oracle["expected_four_fields"])
    expected["config"] = {
        **deepcopy(catalog["profiles"][0]["config"]),
        **{key: value for key, value in expected["config"].items() if key != "construction"},
    }
    assert expected["model_alias"] == catalog["profiles"][0]["model_alias"]
    assert expected["harness"] == catalog["profiles"][0]["harness"]
    assert plan.draft.model_dump(mode="json") == expected
    pair(
        "propose_selection",
        {"selection": selection},
        {"candidate": expected, "candidate_digest": staged.digest(expected), "confirmable": False, "executes_actions": False},
    )
    state("finish")
    final_schema = json.loads((args.out / "4-finish-validation-schema.json").read_text())
    assert "finish_proposal" in json.dumps(final_schema)
    assert "refuse_request" not in json.dumps(final_schema)
    assert "record_requirements" not in json.dumps(final_schema)
    source_paths = [
        "services/runtime/src/runtime/execution/" + name + ".py"
        for name in [
            "builder_staged_intent_v4",
            "builder_staged_tool_policy_v5",
            "builder_staged_tool_policy_v4",
            "builder_staged_tool_protocol_v5",
            "builder_staged_tool_protocol_v4",
            "builder_model14_resource_v24",
            "builder_native_grammar",
            "builder_tool_decision_v18",
            "builder_planner",
            "builder_patch",
        ]
    ]
    source_paths.extend(
        [
            "packages/contract/src/ai_contract/builder_literal_roles_v1.py",
            "packages/contract/src/ai_contract/builder_configuration_roles_v1.py",
            str(Path(__file__).relative_to(ROOT)),
        ]
    )
    prepared = {
        "protocol": "c-staged-five-whole-prompt-budget-v5-three-roles-bound",
        "case_id": scenario["case_id"],
        "states": states,
        "source_sha256": {p: sha((ROOT / p).read_bytes()) for p in source_paths},
        "original_case_sha256": sha(frozen.read_bytes()),
        "original_oracle_sha256": sha(oracle_path.read_bytes()),
        "catalog_sha256": sha(raw),
        "expected_four_sha256": write(args.out / "expected-four-private.json", expected),
        "scope": (
            "Hypothetical correct five-step path using prior V20 actual alice catalog as future-derived estimate, NOT current authorization. "
            "Future START scope, actual resource timestamps/budgets/call IDs/seq are not yet observed; "
            "this is not exact actual Run replay or proof of future admission."
        ),
        "dynamic_preservation": (
            "Full original request/history/baseline/capabilities and every arguments/result/candidate/catalog retained; no truncation."
        ),
        "actual_model_calls": 0,
        "actual_tokenizer_calls": 0,
        "workflow_writes": 0,
        "expression_checks": {"three_source_scopes_unique": True, "persona_and_config_refs_singleton": True, "wrong_chat_rejected": True, "config_null_rejected": True, "persona_null_rejected": True, "full_four_exact": True, "initial_only_read": True, "after_read_refusal_and_clarification_retained": True, "candidate_only_finish": True, "actual_models_discovery_before_selection": True},
    }
    write(args.out / "prepared.json", prepared)
    print(
        json.dumps(
            {
                "prepared": str(args.out / "prepared.json"),
                "sha256": sha((args.out / "prepared.json").read_bytes()),
                "states": len(states),
                "model_calls": 0,
                "tokenizer_calls": 0,
            }
        )
    )


if __name__ == "__main__":
    main()
