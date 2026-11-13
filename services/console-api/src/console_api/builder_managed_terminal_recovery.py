"""Pure proof for explicit reconciliation of an original failed managed Run.

No RPC, DB mutation, proposal or retry occurs here. Callers must reauthorize the
current human, obtain a fresh signed private inspect, then compare a fresh source
basis in the final transaction before changing only the original Turn state.
"""

from __future__ import annotations

import re
from copy import deepcopy

from . import builder_managed_client as client
from .builder_contracts import canonical_json, payload_digest
from .builder_failure_diagnostics import unavailable_result

SNAPSHOT_KEYS = {
    "tenant_id",
    "user_id",
    "session_id",
    "turn_id",
    "agent_id",
    "version",
    "session_revision",
    "pending_action_id",
    "turn_state",
    "turn_input",
    "turn_input_digest",
    "turn_result_digest",
}
RUNTIME_KEYS = {"run_id", "agent_id", "version", "definition_digest", "state", "last_seq"}


def invalid():
    raise ValueError("Original managed terminal recovery proof unavailable or changed")


def same(left, right):
    if canonical_json(left) != canonical_json(right):
        invalid()


def sha(value):
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        invalid()
    return value


def text(value):
    if type(value) is not str or not value or len(value) > 128:
        invalid()
    return value


def checked_source(snapshot, operator):
    """Only a caller-owned fresh snapshot, never a client-submitted source body."""
    if type(snapshot) is not dict or set(snapshot) != SNAPSHOT_KEYS:
        invalid()
    canonical_json(snapshot)
    for key in ("tenant_id", "user_id", "session_id", "turn_id", "agent_id", "version"):
        text(snapshot[key])
    same(snapshot["tenant_id"], operator.tenant)
    same(snapshot["user_id"], operator.user)
    if (
        type(snapshot["turn_state"]) is not str
        or snapshot["turn_state"] not in {"planning", "unknown"}
        or type(snapshot["session_revision"]) is not int
        or snapshot["session_revision"] < 1
        or snapshot["agent_id"].startswith("platform-builder-")
    ):
        invalid()
    if snapshot["pending_action_id"] is not None:
        invalid()
    sha(snapshot["turn_input_digest"])
    sha(snapshot["turn_result_digest"])
    data = snapshot["turn_input"]
    if type(data) is not dict or type(data.get("managed_run")) is not dict or type(data.get("planner_input")) is not dict:
        invalid()
    binding = data["managed_run"]
    version, policy = client.bound_profile(binding)
    resources, native = client.bound_resource(binding), client.bound_native(binding)
    # This new contract does not silently reinterpret legacy receipts as a new
    # native/resource-bound terminal proof.
    if resources is None or native is None:
        invalid()
    same(binding.get("planner_input_digest"), payload_digest(data["planner_input"]))
    same(binding.get("session_revision"), snapshot["session_revision"])
    if type(binding.get("session_revision")) is not int:
        invalid()
    run_id = text(binding.get("run_id"))
    if re.fullmatch(r"run_[A-Za-z0-9_-]{1,124}", run_id) is None:
        invalid()
    sha(binding.get("definition_digest"))
    return binding, version, policy, resources | native


def source_basis(snapshot, operator):
    checked_source(snapshot, operator)
    return payload_digest(snapshot)


def verified_terminal(snapshot, runtime, operator):
    """Produce only a failure/cancellation outcome, never a proposal candidate.

    Runtime `complete` is the private API's complete owned-event projection;
    working/submitted or a missing/malformed receipt is not a no-effect proof.
    Logical terminal state is deliberately not physical process-stop evidence.
    """
    binding, version, policy, pins = checked_source(snapshot, operator)
    if (
        type(runtime) is not dict
        or not {"protocol", "run_id", "session_id", "turn_id", "state", "complete", "result", "metadata", "managed_run"} <= set(runtime)
        or runtime.get("protocol") != "managed-builder-run-response-v1"
    ):
        invalid()
    state = runtime.get("state")
    if (
        type(state) is not str
        or state not in {"failed", "canceled"}
        or runtime.get("complete") is not True
        or runtime.get("result") is not None
    ):
        invalid()
    for key, expected in {
        "run_id": binding["run_id"],
        "session_id": snapshot["session_id"],
        "turn_id": snapshot["turn_id"],
    }.items():
        same(runtime.get(key), expected)
    metadata, managed = runtime.get("metadata"), runtime.get("managed_run")
    if type(metadata) is not dict or type(managed) is not dict or set(managed) != RUNTIME_KEYS:
        invalid()
    expected_metadata = {
        "tenant_id": operator.tenant,
        "subject": "human:" + operator.user,
        "definition_digest": binding["definition_digest"],
        "input_digest": binding["planner_input_digest"],
        "agent_version": version,
        "planning_policy": policy,
        **pins,
    }
    for key, expected in expected_metadata.items():
        same(metadata.get(key), expected)
    for key, expected in {
        "run_id": binding["run_id"],
        "version": version,
        "definition_digest": binding["definition_digest"],
        "state": state,
    }.items():
        same(managed.get(key), expected)
    if (
        type(managed["agent_id"]) is not str
        or not managed["agent_id"].startswith("platform-builder-")
        or managed["agent_id"] == snapshot["agent_id"]
        or type(managed["last_seq"]) is not int
        or managed["last_seq"] < 1
    ):
        invalid()
    terminal = {"state": state, "managed_run": managed, "metadata": expected_metadata}
    scope = {key: snapshot[key] for key in ("tenant_id", "user_id", "session_id", "turn_id", "agent_id", "version")}
    scope.update(
        run_id=binding["run_id"], definition_digest=binding["definition_digest"], agent_version=version, planning_policy=policy, **pins
    )
    return {
        "protocol": "builder-managed-terminal-recovery-v1",
        "scope": scope,
        "source_basis_digest": payload_digest(snapshot),
        "runtime_terminal_digest": payload_digest(terminal),
        "basis_digest": payload_digest({"source": snapshot, "terminal": terminal}),
        "previous_result_digest": snapshot["turn_result_digest"],
        "runtime_state": state,
        "turn_state": "failed" if state == "failed" else "cancelled",
        "result": unavailable_result(local_code="BUILDER_MANAGED_LOOP_FAILED"),
        "authorizes_new_run": False,
        "executes_actions": False,
        "inference_physically_stopped": False,
    }


def validate_confirmation(body, fresh_preview):
    """A posted old digest is not authorization; caller rebuilt fresh_preview."""
    if (
        type(body) is not dict
        or set(body) != {"confirmed", "run_id", "definition_digest", "basis_digest"}
        or body.get("confirmed") is not True
    ):
        invalid()
    if type(fresh_preview) is not dict or fresh_preview.get("protocol") != "builder-managed-terminal-recovery-v1":
        invalid()
    scope = fresh_preview["scope"]
    for key in ("run_id", "definition_digest"):
        same(body.get(key), scope[key])
    same(sha(body["basis_digest"]), fresh_preview["basis_digest"])
    if fresh_preview.get("turn_state") not in {"failed", "cancelled"}:
        invalid()
    return deepcopy(fresh_preview)
