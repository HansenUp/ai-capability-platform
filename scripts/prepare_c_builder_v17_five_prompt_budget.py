"""Root/C private hypothetical full prompt preparation; no model/tokenizer or workflow writes."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(p) for family in ("services", "packages", "harness-adapters", "mcp-servers") for p in (ROOT / family).glob("*/src")]
from console_api.builder_planning_context import ModelProfile  # noqa: E402
from runtime.execution import builder_staged_intent as staged  # noqa: E402
from runtime.execution import builder_staged_tool_policy_v1 as policy  # noqa: E402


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
    frozen = ROOT / "docs/evidence/product-mainline-c-20261109/acceptance-inputs-oracles-private-root-c.json"
    assert sha(frozen.read_bytes()) == "296b4434856848611d6dc835425a8410d0b2c8625a94b56ae80b6d1c1e3bff7e"
    scenario = next(v for v in json.loads(frozen.read_bytes())["cases"] if v["case_id"] == "BUILDER-TEXT-C01")
    original = {"message": scenario["natural_message"], "history": [], "baseline": None, "capabilities": None}
    literals = staged.literal_catalog(original)
    # Syntactic extraction only for the hypothetical correct-oracle path. Never model-output repair.
    quoted = original["message"].split("“")[1].split("”")[0]
    persona = [v for v in literals if v["text"] == quoted and v["kind"] != "config_assignment"]
    assignment = [v for v in literals if v["kind"] == "config_assignment"]
    assert len(persona) == len(assignment) == 1
    native = {
        "protocol": "builder-staged-native-requirements-v1",
        "execution": "standalone",
        "rag_generation": None,
        "persona_ref": persona[0]["literal_ref"],
        "config_merge_ref": assignment[0]["literal_ref"],
    }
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
    pair("read_current_draft", {}, {"baseline": None})
    state("record")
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
    expected = {
        "system_prompt": quoted,
        "model_alias": catalog["profiles"][0]["model_alias"],
        "harness": catalog["profiles"][0]["harness"],
        "config": deepcopy(catalog["profiles"][0]["config"]),
    }
    destination = expected["config"]
    for key in assignment[0]["path"][:-1]:
        destination = destination.setdefault(key, {})
    destination[assignment[0]["path"][-1]] = json.loads(assignment[0]["text"])
    assert plan.draft.model_dump(mode="json") == expected
    pair(
        "propose_selection",
        {"selection": selection},
        {"candidate": expected, "candidate_digest": staged.digest(expected), "confirmable": False, "executes_actions": False},
    )
    state("finish")
    source_paths = [
        "services/runtime/src/runtime/execution/" + name + ".py"
        for name in [
            "builder_staged_intent",
            "builder_staged_tool_policy_v1",
            "builder_staged_tool_protocol_v1",
            "builder_model14_resource_v24",
            "builder_native_grammar",
        ]
    ]
    source_paths.append(str(Path(__file__).relative_to(ROOT)))
    prepared = {
        "protocol": "c-staged-five-whole-prompt-budget-v1",
        "case_id": scenario["case_id"],
        "states": states,
        "source_sha256": {p: sha((ROOT / p).read_bytes()) for p in source_paths},
        "original_case_sha256": sha(frozen.read_bytes()),
        "catalog_sha256": sha(raw),
        "expected_four_sha256": write(args.out / "expected-four-private.json", expected),
        "scope": (
            "Hypothetical correct five-step path with real current authorized create-context model template. "
            "Future START scope, actual resource timestamps/budgets/call IDs/seq are not yet observed; "
            "this is not exact actual Run replay or proof of future admission."
        ),
        "dynamic_preservation": (
            "Full original request/history/baseline/capabilities and every arguments/result/candidate/catalog retained; no truncation."
        ),
        "actual_model_calls": 0,
        "actual_tokenizer_calls": 0,
        "workflow_writes": 0,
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
