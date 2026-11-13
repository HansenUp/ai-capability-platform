"""Validate an authenticated original Run archive against complete independent input.

Offline read-only: no model, HTTP, DB writes or repair of missing historical data.
Digest checks establish archive consistency, never remote origin attestation.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def validate_archive(*, events, snapshot, run_input, locked_spec, run_id, subject):
    from runtime.execution import local_generation as generation
    from runtime.quality import common
    from runtime.run import invariant
    from runtime.state.db import AgentVersion

    def require(condition):
        if not condition:
            raise ValueError("Original single-turn local Run evidence incomplete or rebound")

    fields = {
        "tenant_id",
        "agent_id",
        "version",
        "model_alias",
        "harness",
        "system_prompt",
        "config",
        "harness_version",
        "model_resolved",
        "skills_digest",
        "skills_lock",
        "tools_schema_version",
        "retrieval_config",
    }
    require(type(snapshot) is dict and fields <= set(snapshot))
    agent = AgentVersion(**{k: snapshot[k] for k in fields})
    require(type(events) is list and len(events) > 0 and all(e.get("run_id") == run_id for e in events))
    seqs = [e.get("seq") for e in events]
    require(all(type(n) is int for n in seqs) and seqs == sorted(set(seqs)))
    require(run_input.get("run_id") == run_id and isinstance(run_input.get("messages"), list))
    require(run_input.get("source_kind") in {"persisted_db_export", "frozen_request_reconstruction"})
    messages = run_input["messages"]
    require(run_input.get("fingerprint") == invariant.message_hash(messages))

    def one(kind):
        selected = [e for e in events if e.get("type") == kind]
        require(len(selected) == 1)
        return selected[0]

    created, request, response = one("run.created"), one("model.request"), one("model.response")
    require(created["seq"] < request["seq"] < response["seq"])
    original = created["payload"]
    require(
        original.get("agent_id") == agent.agent_id
        and original.get("agent_version") == agent.version
        and original.get("subject") == subject
        and original.get("model_alias") == agent.model_alias
    )
    require(original.get(invariant.INITIAL_MESSAGES_HASH) == invariant.message_hash(messages))
    source = original.get("quality_source", {})
    require(source.get("config_digest") == common.config_digest(agent) and source.get("snapshot_digest") == common.snapshot_digest(agent))
    formatted = "".join(text for _, text in generation.prompt_parts(agent, messages))
    cfg = generation.config_of(agent)
    require(cfg is not None)
    require(
        type(locked_spec) is dict
        and locked_spec.get("manifest_digest") == cfg["model_digest"]
        and common.digest({k: v for k, v in locked_spec.items() if k != "manifest_digest"}) == cfg["model_digest"]
    )
    declared = request["payload"].get("local_generation", {})
    require(declared.get("model_digest") == cfg["model_digest"] and declared.get("prompt_sha256") == common.digest(formatted))
    payload = response["payload"]
    require(
        payload.get("local_generation_execution_binding")
        == {"run_id": run_id, "model_request_seq": request["seq"], "agent_id": agent.agent_id, "version": agent.version}
    )
    generation.validate_execution_receipt(
        payload.get("local_generation_execution_receipt"),
        formatted=formatted,
        expected_manifest=cfg["model_digest"],
        expected_spec=locked_spec,
        output_text=payload["text"],
        usage=payload["usage"],
    )
    return {
        "protocol": "weekly-local-run-archive-check-v1",
        "run_id": run_id,
        "request_seq": request["seq"],
        "response_seq": response["seq"],
        "complete_snapshot_input_receipt_binding": True,
        "origin_attestation": False,
        "input_archive_source": run_input["source_kind"],
        "collector_read_run_input_api": False,
        "matches_created_initial_messages_hash": True,
        "product_accepted": False,
        "answer_semantics_checked": False,
        "terminal_state_verified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("events", "snapshot", "run-input", "locked-spec"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--subject", required=True)
    args = parser.parse_args()

    def read(path):
        return json.loads(path.read_text())

    print(
        json.dumps(
            validate_archive(
                events=read(args.events),
                snapshot=read(args.snapshot),
                run_input=read(args.run_input),
                locked_spec=read(args.locked_spec),
                run_id=args.run_id,
                subject=args.subject,
            )
        )
    )


if __name__ == "__main__":
    main()
