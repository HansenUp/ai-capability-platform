"""Archive completeness, not origin attestation or real model qualification."""

from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from test_local_generation_cli_prompt_b import demo_agent, fake_cli  # noqa: F401 - pure fake model fixtures

from runtime.execution import local_generation as generation
from runtime.quality import common
from runtime.run import invariant
from runtime.state.db import AgentVersion

spec = spec_from_file_location("target_archive", Path(__file__).resolve().parents[3] / "scripts/weekly_builder_target_evidence_b.py")
archive = module_from_spec(spec)
spec.loader.exec_module(archive)


@pytest.fixture
def original(fake_cli):  # noqa: F811
    manifest, state = fake_cli
    snapshot = {
        "tenant_id": "synthetic",
        "agent_id": "public",
        "version": "1",
        "model_alias": "local-qwen",
        "harness": "mock",
        "system_prompt": "Public fixed persona",
        "config": {"tools": [], "local_generation": {"policy": generation.POLICY, "model_digest": manifest}},
        **{
            k: None
            for k in ["harness_version", "model_resolved", "skills_digest", "skills_lock", "tools_schema_version", "retrieval_config"]
        },
    }
    agent = AgentVersion(**snapshot)
    messages = [{"role": "user", "content": "Public unrelated input"}]
    formatted = "".join(t for _, t in generation.prompt_parts(agent, messages))
    output = generation._generate(formatted, manifest)
    rid, subject = "run_synthetic", "human:synthetic"
    payloads = [
        (
            "run.created",
            {
                "agent_id": "public",
                "agent_version": "1",
                "model_alias": "local-qwen",
                "subject": subject,
                invariant.INITIAL_MESSAGES_HASH: invariant.message_hash(messages),
                "quality_source": common.source_binding(agent),
            },
        ),
        ("model.request", {"local_generation": generation.evidence(agent, messages)}),
        (
            "model.response",
            {
                "text": output["text"],
                "usage": output,
                "local_generation_execution_receipt": output["execution_receipt"],
                "local_generation_execution_binding": {"run_id": rid, "model_request_seq": 2, "agent_id": "public", "version": "1"},
            },
        ),
    ]
    return dict(
        events=[{"run_id": rid, "seq": i, "type": kind, "payload": p} for i, (kind, p) in enumerate(payloads, 1)],
        snapshot=snapshot,
        run_input={
            "source_kind": "persisted_db_export",
            "run_id": rid,
            "messages": messages,
            "fingerprint": invariant.message_hash(messages),
        },
        locked_spec=state["spec"],
        run_id=rid,
        subject=subject,
    )


def test_complete_archive_requires_actual_response_receipt_and_original_snapshot_input(original):
    result = archive.validate_archive(**original)
    assert result["complete_snapshot_input_receipt_binding"] is True
    assert result["origin_attestation"] is False and result["product_accepted"] is False


@pytest.mark.parametrize(
    "mutation", ["missing_receipt", "snapshot", "input", "subject", "run", "request", "binding", "response", "manifest", "sequence"]
)
def test_missing_or_rebound_inputs_cannot_be_replaced_by_request_fresh_declaration(original, mutation):
    value = deepcopy(original)
    request = value["events"][1]["payload"]
    response = value["events"][2]["payload"]
    if mutation == "missing_receipt":
        response.pop("local_generation_execution_receipt")
    elif mutation == "snapshot":
        value["snapshot"]["system_prompt"] = "Replaced persona"
    elif mutation == "input":
        value["run_input"]["messages"][0]["content"] = "Replaced user input"
        value["run_input"]["fingerprint"] = invariant.message_hash(value["run_input"]["messages"])
    elif mutation == "subject":
        value["subject"] = "human:other"
    elif mutation == "run":
        value["run_id"] = "run_other"
    elif mutation == "request":
        request["local_generation"]["prompt_sha256"] = "f" * 64
    elif mutation == "binding":
        response["local_generation_execution_binding"]["model_request_seq"] = 1
    elif mutation == "response":
        response["text"] = "Replacement answer"
    elif mutation == "manifest":
        value["locked_spec"]["files"][value["locked_spec"]["weight"]]["sha256"] = "f" * 64
    else:
        value["events"][2]["seq"] = 2
    with pytest.raises((ValueError, generation.LocalGenerationError)):
        archive.validate_archive(**value)


def test_frozen_reconstruction_is_explicitly_not_claimed_as_run_input_api_read(original):
    original["run_input"]["source_kind"] = "frozen_request_reconstruction"
    result = archive.validate_archive(**original)
    assert result["input_archive_source"] == "frozen_request_reconstruction"
    assert result["collector_read_run_input_api"] is False
    assert result["matches_created_initial_messages_hash"] is True


def test_rehashed_receipt_and_changed_artifact_file_cannot_rebind_original_lock_digest(original):
    value = deepcopy(original)
    spec = value["locked_spec"]
    spec["files"][spec["weight"]]["sha256"] = "f" * 64
    receipt = value["events"][2]["payload"]["local_generation_execution_receipt"]
    receipt["artifact_sha256"]["weight"] = "f" * 64
    receipt["receipt_digest"] = generation._canonical_digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
    with pytest.raises(ValueError):
        archive.validate_archive(**value)


def test_binding_only_collector_does_not_claim_terminal_or_origin_attestation(original):
    checked = archive.validate_archive(**original)
    assert checked["terminal_state_verified"] is False and checked["origin_attestation"] is False
