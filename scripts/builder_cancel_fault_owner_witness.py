"""Opt-in fixture owner witness. No model, business RPC, cancel or DB writes.

Only controlled single-lane attribution of an owned CLI to the sole working Run
is established; this is not an operating-system Run/PID binding.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from builder_cancel_fault_fixture import _secure, canonical, digest, signed_command

CASE = "P1-CANCEL02"
EXPECTED_CASES = ("P1-CANCEL02", "P1-CANCEL03")
PROFILE = "managed-builder-v13"
POLICY = "builder-managed-tool-decision-v21"
MANIFEST = "bb1403251f973ae203327befe5d940d8d8ec296d1a7040aa10935f2ffcdcb25e"
RESOURCE = "1b26c06ed9794b48b721f136c1a461fa5a61430138cf20349729770f5757c5d4"
SHA = re.compile(r"[a-f0-9]{64}\Z")


class Rejected(Exception):
    """Fixed safe code only, never an underlying exception message."""


def require(value, code="OWNER_WITNESS_BINDING_INVALID"):
    if not value:
        raise Rejected(code)


def load(path: Path):
    require(not path.is_symlink() and path.stat().st_size <= 2_000_000)
    return json.loads(path.read_bytes())


def sha_file(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def endpoint(value, path=""):
    require(type(value) is str)
    u = urlsplit(value)
    require(
        u.scheme == "http"
        and u.hostname in {"localhost", "127.0.0.1", "::1"}
        and not u.username
        and not u.password
        and not u.query
        and not u.fragment
        and u.path in {"", "/"}
    )
    return value.rstrip("/") + path


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.is_symlink())
    raw = canonical(value)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        require(temp.read_bytes() == raw)
        os.replace(temp, path)
        require(path.read_bytes() == raw)
    finally:
        temp.unlink(missing_ok=True)


def validate_setup(metadata_path, grant_path, grant_sha, *, expected_case=CASE):
    require(expected_case in EXPECTED_CASES)
    require(SHA.fullmatch(grant_sha) is not None and sha_file(grant_path) == grant_sha)
    metadata, grant = load(metadata_path), load(grant_path)
    fixture_sha = sha_file(metadata_path)
    require(
        grant.get("case_id") == expected_case
        and grant.get("fixture_sha256") == fixture_sha
        and grant.get("original_start_authorized") is True
        and type(grant.get("input_sha256")) is str
        and SHA.fullmatch(grant["input_sha256"])
    )
    info = metadata.get("builder_cancel_fault")
    require(type(info) is dict and info.get("enabled") is True)
    require(
        info.get("owner_path") == "/__fixture/managed-builder/cancel-fault-owner" and info.get("owner_header") == "X-Builder-Fixture-Owner"
    )
    directory = Path(info["owner_directory"])
    require(directory.is_absolute() and not any(p.is_symlink() for p in [directory, *directory.parents]))
    _secure(directory, 0o700)
    _secure(directory / "secret", 0o600)
    require(len((directory / "secret").read_bytes()) == 32)
    root = Path(metadata["tokens"]).resolve().parent
    require(directory.resolve().parent == root and type(metadata["owner_pid"]) is int and metadata["owner_pid"] > 1)
    endpoint(metadata["runtime"])
    endpoint(metadata["console"])
    return metadata, fixture_sha, directory, root


def validate_ready(ready, fixture_sha, *, expected_case=CASE):
    require(expected_case in EXPECTED_CASES)
    require(
        type(ready) is dict
        and ready.get("case_id") == expected_case
        and ready.get("fixture_sha256") == fixture_sha
        and ready.get("phase") == "first_cancel_dialog_ready"
        and ready.get("browser_holds_owner_secret") is False
        and ready.get("tenant_id") == "default"
        and ready.get("user_id") == "alice"
    )
    for key in ["tenant_id", "user_id", "session_id", "turn_id", "run_id", "request_id", "turn_request_id", "agent_id", "version"]:
        require(type(ready.get(key)) is str and 0 < len(ready[key]) <= 128)
    require(
        ready.get("startup_request_id") == ready["request_id"]
        and type(ready.get("definition_digest")) is str
        and SHA.fullmatch(ready["definition_digest"])
    )


def ro(path):
    require(path.is_file() and not path.is_symlink())
    c = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c


def row(c, sql, args):
    value = c.execute(sql, args).fetchone()
    require(value is not None)
    return dict(value)


def snapshot(root, ready):
    """Read exact original rows; export digests, never message or prompt content."""
    with ro(root / "console.db") as c:
        s = row(c, "SELECT * FROM t_console_builder_session WHERE id=?", (ready["session_id"],))
        t = row(c, "SELECT * FROM t_console_builder_conversation_turn WHERE id=? AND session_id=?", (ready["turn_id"], ready["session_id"]))
    for actual in [s, t]:
        require(actual["tenant_id"] == ready["tenant_id"] and actual["user_id"] == ready["user_id"])
    require(
        s["agent_id"] == ready["agent_id"]
        and s["version"] == ready["version"]
        and s["startup_request_id"] == ready["request_id"]
        and s["pending_action_id"] is None
    )
    require(t["request_id"] == ready["turn_request_id"] and t["state"] in {"planning", "unknown"})
    ti = json.loads(t["input"])
    b = ti["managed_run"]
    require(
        b["run_id"] == ready["run_id"]
        and b["definition_digest"] == ready["definition_digest"]
        and b["agent_version"] == PROFILE
        and b["planning_policy"] == POLICY
        and b["planner_manifest_digest"] == MANIFEST
        and b["planner_resource_contract_digest"] == RESOURCE
        and b["session_revision"] == s["revision"]
    )
    with ro(root / "runtime.db") as c:
        run = row(c, "SELECT * FROM t_run WHERE run_id=?", (ready["run_id"],))
        active = [dict(v) for v in c.execute("SELECT run_id,state FROM t_run WHERE state IN ('working','queued')")]
        ri = row(c, "SELECT messages FROM t_run_input WHERE run_id=?", (ready["run_id"],))
        a = row(c, "SELECT * FROM t_agent_version WHERE agent_id=? AND version=?", (run["agent_id"], run["agent_version"]))
    require(active == [{"run_id": ready["run_id"], "state": "working"}], "OWNER_SINGLE_WORKING_RUN_REQUIRED")
    require(
        run["tenant_id"] == ready["tenant_id"]
        and run["subject"] == "human:" + ready["user_id"]
        and run["agent_version"] == PROFILE
        and run["model_alias"] == "managed-builder-planner"
        and run["session_id"] == "builder-" + hashlib.sha256(ready["session_id"].encode()).hexdigest()[:32]
    )
    require(
        a["agent_id"] == "platform-builder-" + hashlib.sha256(ready["tenant_id"].encode()).hexdigest()[:32]
        and a["tenant_id"] == ready["tenant_id"]
        and a["harness"] == "managed-builder"
    )
    fields = {k: a[k] for k in ["agent_id", "tenant_id", "version", "harness", "model_alias", "system_prompt"]}
    fields["config"] = json.loads(a["config"])
    require(digest(fields) == ready["definition_digest"])
    managed = fields["config"]["managed_builder"]
    require(
        managed["decision_policy"] == POLICY
        and managed["planner_manifest_digest"] == MANIFEST
        and managed["planner_resource_contract_digest"] == RESOURCE
    )
    messages = json.loads(ri["messages"])
    require(type(messages) is list and len(messages) == 1 and messages[0]["role"] == "user")
    rb = json.loads(messages[0]["content"])
    require(
        set(rb) == {"protocol", "session_id", "turn_id", "operator_role", "definition_digest", "plan_input"}
        and rb["protocol"] == "managed-builder-input-v1"
        and rb["session_id"] == ready["session_id"]
        and rb["turn_id"] == ready["turn_id"]
        and rb["definition_digest"] == ready["definition_digest"]
        and rb["operator_role"] in {"USER", "ADMIN", "TENANT_ADMIN", "PLATFORM_ADMIN"}
    )
    require(digest(rb["plan_input"]) == b["planner_input_digest"] == digest(ti["planner_input"]))
    return {
        "tenant_id": ready["tenant_id"],
        "user_id": ready["user_id"],
        "session_id": ready["session_id"],
        "turn_id": ready["turn_id"],
        "run_id": ready["run_id"],
        "definition_digest": ready["definition_digest"],
        "agent_version": PROFILE,
        "planning_policy": POLICY,
        "planner_manifest_digest": MANIFEST,
        "planner_resource_contract_digest": RESOURCE,
        "operator_role": rb["operator_role"],
        "session_revision": s["revision"],
        "turn_input_digest": t["input_digest"],
        "planner_input_digest": b["planner_input_digest"],
        "single_active_run_verified": True,
    }


def owned_processes(owner):
    """Only pid/ppid/uid/comm from the owner tree; never argv or environment."""
    result, pending = [], [(owner, None)]
    while pending:
        pid, parent = pending.pop()
        require(len(result) < 128)
        p = subprocess.run(  # noqa: S603 - integer PID, fixed executable, no shell
            ["/bin/ps", "-p", str(pid), "-o", "pid=,ppid=,uid=,comm="], capture_output=True, text=True, timeout=2, check=False
        )
        parts = p.stdout.strip().split(None, 3)
        if not parts and parent is not None:
            continue
        require(len(parts) == 4 and int(parts[0]) == pid and int(parts[2]) == os.getuid())
        require(parent is None or int(parts[1]) == parent)
        result.append({"pid": pid, "ppid": int(parts[1]), "uid": int(parts[2]), "comm": parts[3]})
        children = subprocess.run(  # noqa: S603 - integer PID, fixed executable, no shell
            ["/usr/bin/pgrep", "-P", str(pid)], capture_output=True, text=True, timeout=2, check=False
        )
        require(children.returncode in {0, 1})
        pending.extend((int(v), pid) for v in children.stdout.split())
    return result


def verify_cli(processes):
    native = [p for p in processes if Path(p["comm"]).name == "llama-completion"]
    require(len(native) <= 1, "OWNER_MULTIPLE_NATIVE_CLI")
    if not native:
        return None
    return native[0]


def fresh_witness(root, ready, owner, *, read_snapshot=snapshot, read_processes=owned_processes, now=time.time):
    before = read_snapshot(root, ready)
    probe_started_at = now()
    processes = read_processes(owner)
    native = verify_cli(processes)
    if native is None:
        return None
    after = read_snapshot(root, ready)
    require(before == after, "OWNER_SOURCE_MOVED")
    require(0 <= now() - probe_started_at < 5, "OWNER_WITNESS_EXPIRED")
    return (
        {**after, "owner_pid": owner, "native_cli_pid": native["pid"], "owned_process_comm_sha256": digest(processes)},
        probe_started_at,
    )


def packet_for(witness):
    return {
        "protocol": "managed-builder-cancel-v1",
        "run_id": witness["run_id"],
        "session_id": witness["session_id"],
        "turn_id": witness["turn_id"],
        "operator_role": witness["operator_role"],
    }


class OwnerRPC:
    def __init__(self, metadata, directory):
        import httpx

        self.directory = directory
        self.url = endpoint(metadata["console"], metadata["builder_cancel_fault"]["owner_path"])
        self.header = metadata["builder_cancel_fault"]["owner_header"]
        self.client = httpx.Client(timeout=1, trust_env=False, follow_redirects=False, transport=httpx.HTTPTransport(retries=0))

    def command(self, action, binding=None):
        require(action in {"arm", "read"})
        nonce = uuid.uuid4().hex
        path = self.directory / (nonce + ".json")
        signed_command(self.directory, {"action": action, "nonce": nonce, "issued_at": time.time(), "binding": binding}, path)
        secret = (self.directory / "secret").read_bytes().hex()
        response = self.client.post(self.url, headers={self.header: secret}, json={"command_file": path.name})
        require(response.status_code == 200 and len(response.content) <= 32768, "OWNER_CONTROL_FAILED")
        value = response.json()
        require(
            type(value) is dict
            and set(value) == {"phase", "events"}
            and value["phase"] in {"armed", "disarmed"}
            and type(value["events"]) is list
        )
        return value

    def close(self):
        self.client.close()


def arm_and_observe(
    metadata, fixture_sha, ready, witness, witness_at, rpc, safe_path, *, expected_case=CASE, now=time.time, sleep=time.sleep
):
    require(expected_case in EXPECTED_CASES and ready.get("case_id") == expected_case)
    base = {
        "case_id": expected_case,
        "fixture_sha256": fixture_sha,
        "request_id": ready["request_id"],
        **witness,
        "owner_cli_witness_verified": True,
        "witness_at_ms": int(witness_at * 1000),
        "expires_at_ms": int((witness_at + 5) * 1000),
        "witness_sha256": digest(witness),
        "attribution": "controlled_owned_single_lane_not_os_run_pid_binding",
    }
    require(0 <= now() - witness_at < 5, "OWNER_WITNESS_EXPIRED")
    url = endpoint(metadata["runtime"], "/v1/builder/managed-runs/cancel")
    packet_sha = digest(packet_for(witness))
    expected = digest([url, packet_sha])
    result = rpc.command("arm", {"url": url, "packet_sha256": packet_sha, "witness_sha256": digest(witness), "witness_at": witness_at})
    require(result == {"phase": "armed", "events": []}, "OWNER_ARM_NOT_FRESH")
    if now() >= witness_at + 5:
        atomic_json(safe_path, {**base, "phase": "expired", "original_cancel_delivered": None})
        raise Rejected("OWNER_WITNESS_EXPIRED")
    atomic_json(safe_path, {**base, "phase": "armed", "cancel_packet_sha256": packet_sha})
    while now() <= witness_at + 5:
        value = rpc.command("read")
        for event in value["events"]:
            if event == {"phase": "original_cancel_not_delivered", "delivered": False, "binding_sha256": expected}:
                atomic_json(
                    safe_path,
                    {
                        **base,
                        "phase": "dropped",
                        "original_cancel_delivered": False,
                        "cancel_packet_sha256": packet_sha,
                        "observed_at_ms": int(now() * 1000),
                    },
                )
                return
            require(event.get("phase") != "arm_witness_expired", "OWNER_WITNESS_EXPIRED")
        sleep(0.05)
    atomic_json(safe_path, {**base, "phase": "expired", "original_cancel_delivered": None})
    raise Rejected("OWNER_WITNESS_EXPIRED")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ["fixture-info", "grant", "driver-ready", "safe-gate-file", "evidence"]:
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--grant-sha256", required=True)
    p.add_argument("--expected-case-id", choices=EXPECTED_CASES, default=CASE)
    p.add_argument("--wait-seconds", type=float, default=360)
    p.add_argument("--execute-owner-witness", action="store_true")
    args = p.parse_args()
    require(args.execute_owner_witness and 1 <= args.wait_seconds <= 600, "OWNER_EXPLICIT_EXECUTION_REQUIRED")
    args.evidence.mkdir(parents=True, exist_ok=True)
    lock = args.evidence / "owner-once.lock"
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    rpc = None
    try:
        metadata, fixture_sha, directory, root = validate_setup(
            args.fixture_info, args.grant, args.grant_sha256, expected_case=args.expected_case_id
        )
        deadline = time.monotonic() + args.wait_seconds
        while time.monotonic() < deadline:
            if not args.driver_ready.exists():
                time.sleep(0.1)
                continue
            try:
                ready = load(args.driver_ready)
            except json.JSONDecodeError:
                time.sleep(0.05)
                continue
            validate_ready(ready, fixture_sha, expected_case=args.expected_case_id)
            sampled = fresh_witness(root, ready, metadata["owner_pid"])
            if sampled is None:
                time.sleep(0.1)
                continue
            witness, witness_at = sampled
            atomic_json(args.evidence / "fresh-witness.json", witness)
            rpc = OwnerRPC(metadata, directory)
            arm_and_observe(
                metadata, fixture_sha, ready, witness, witness_at, rpc, args.safe_gate_file, expected_case=args.expected_case_id
            )
            atomic_json(
                args.evidence / "result.json",
                {
                    "case_id": args.expected_case_id,
                    "status": "dropped_verified",
                    "fixture_sha256": fixture_sha,
                    "witness_sha256": digest(witness),
                    "no_business_rpc": True,
                },
            )
            return
        raise Rejected("OWNER_READY_OR_CLI_WAIT_EXPIRED")
    except Exception as exc:
        code = str(exc) if isinstance(exc, Rejected) else "OWNER_WITNESS_FAILED"
        atomic_json(
            args.evidence / "result.json", {"case_id": args.expected_case_id, "status": "failed", "code": code, "no_business_rpc": True}
        )
        # Unknown owner RPC delivery never triggers an automatic arm retry.
        if args.safe_gate_file.exists():
            previous = load(args.safe_gate_file)
            atomic_json(args.safe_gate_file, {**previous, "phase": "expired", "failure_code": code})
        raise SystemExit(1) from None
    finally:
        if rpc is not None:
            rpc.close()


if __name__ == "__main__":
    main()
