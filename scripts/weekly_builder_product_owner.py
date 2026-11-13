"""Explicitly gated owner of one frozen UI case; default is preparation only.

No business HTTP mutations: only the independent browser driver may operate UI.
Secrets and ready metadata remain private; archived logs are redacted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from local_validation_env import load_model_env

NODE = shutil.which("node") or "node"
ROOT = Path(__file__).resolve().parents[1]
CASES = ("WB26-C-TXT-N01", "WB26-C-TXT-N02", "WB26-C-TXT-N03")
DEFAULT_PREPARED_CASE = "WB26-C-TXT-N02"
NAMED_CHOICE = {"type": "function", "function": {"name": "record_semantic_extraction_v9"}}
DRIVER = "apps/console-web/tests/browser/weekly-builder-v6-independent-live.test.mjs"
PUBLIC_CASE = "WB26-PUBLIC-FORM-Q01"
PUBLIC_DRIVER = "apps/console-web/tests/browser/weekly-builder-public-form-quality-live.test.mjs"
PUBLIC_HELPER = "apps/console-web/tests/browser/local-generation-receipt-independent-c.mjs"
RAG_HELPER = "apps/console-web/tests/browser/local-rag-receipt-independent-c.mjs"
RAG_V3_HELPER = "apps/console-web/tests/browser/local-rag-v3-receipt-independent-c.mjs"
RAG_V4_HELPER = "apps/console-web/tests/browser/local-rag-v4-receipt-independent-c.mjs"
RAG_TYPED_HELPER = "apps/console-web/tests/browser/local-rag-typed-quality-receipt-b.mjs"
MAINLINE_MODES = {
    "clarify_diagnostic": (
        "WB26-CLARIFY-D02",
        "weekly-builder-clarify-diagnostic-live.test.mjs",
        "clarify-d02",
        "WEEKLY_BUILDER_CLARIFY_DIAGNOSTIC_LIVE",
        "WEEKLY_CLARIFY_DIAGNOSTIC",
    ),
    "nl_multiturn": (
        "WB26-NL-MT01",
        "weekly-builder-nl-multiturn-live.test.mjs",
        "nl-multiturn-mt01",
        "WEEKLY_BUILDER_NL_MULTITURN_LIVE",
        "WEEKLY_NL_MULTITURN",
    ),
    "nl_mt02": (
        "WB26-NL-MT02",
        "weekly-builder-nl-multiturn-mt02-live.test.mjs",
        "nl-multiturn-mt02",
        "WEEKLY_BUILDER_NL_MT02_LIVE",
        "WEEKLY_NL_MT02",
    ),
    "local_rag": (
        "WB26-LOCAL-RAG01",
        "weekly-builder-local-rag-mainline-live.test.mjs",
        "local-rag01",
        "WEEKLY_BUILDER_LOCAL_RAG_LIVE",
        "WEEKLY_LOCAL_RAG",
    ),
    "local_rag_v2": (
        "WB26-LOCAL-RAG02",
        "weekly-builder-local-rag-v2-mainline-live.test.mjs",
        "local-rag02",
        "WEEKLY_BUILDER_LOCAL_RAG_V2_LIVE",
        "WEEKLY_LOCAL_RAG_V2",
    ),
    "local_rag03": (
        "WB26-LOCAL-RAG03",
        "weekly-builder-local-rag03-mainline-live.test.mjs",
        "local-rag03",
        "WEEKLY_BUILDER_LOCAL_RAG03_LIVE",
        "WEEKLY_LOCAL_RAG03",
    ),
    "local_rag04": (
        "WB26-LOCAL-RAG04",
        "weekly-builder-local-rag04-mainline-live.test.mjs",
        "local-rag04",
        "WEEKLY_BUILDER_LOCAL_RAG04_LIVE",
        "WEEKLY_LOCAL_RAG04",
    ),
    "local_rag05": (
        "WB26-LOCAL-RAG05",
        "weekly-builder-local-rag05-mainline-live.test.mjs",
        "local-rag05",
        "WEEKLY_BUILDER_LOCAL_RAG05_LIVE",
        "WEEKLY_LOCAL_RAG05",
    ),
    "local_rag06": (
        "WB26-LOCAL-RAG06",
        "weekly-builder-local-rag06-mainline-live.test.mjs",
        "local-rag06",
        "WEEKLY_BUILDER_LOCAL_RAG06_LIVE",
        "WEEKLY_LOCAL_RAG06",
    ),
    "local_rag07": (
        "WB26-LOCAL-RAG07",
        "weekly-builder-local-rag07-mainline-live.test.mjs",
        "local-rag07",
        "WEEKLY_BUILDER_LOCAL_RAG07_LIVE",
        "WEEKLY_LOCAL_RAG07",
    ),
    "local_rag08": (
        "WB26-LOCAL-RAG08",
        "weekly-builder-local-rag08-mainline-live.test.mjs",
        "local-rag08",
        "WEEKLY_BUILDER_LOCAL_RAG08_LIVE",
        "WEEKLY_LOCAL_RAG08",
    ),
    "version_rollback": (
        "WB26-VERSION-RB01",
        "weekly-builder-version-rollback-live.test.mjs",
        "version-rb01",
        "WEEKLY_BUILDER_VERSION_ROLLBACK_LIVE",
        "WEEKLY_VERSION_ROLLBACK",
    ),
}


def closed(url):
    parsed = urlsplit(url)
    if parsed.hostname != "127.0.0.1" or not parsed.port:
        raise ValueError("Only owned loopback endpoints accepted")
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((parsed.hostname, parsed.port)) != 0


def redact(text, environment, tokens):
    values = [value for value in tokens if isinstance(value, str) and value]
    values.extend(v for k, v in environment.items() if v and any(x in k for x in ("SECRET", "TOKEN", "API_KEY")))
    for value in sorted(set(values), key=len, reverse=True):
        if value:
            text = text.replace(value, "[redacted]")
    return text


def bounded_hold_seconds(value):
    seconds = int(value)
    if not 0 <= seconds <= 600:
        raise argparse.ArgumentTypeError("Failure hold must be 0..600 seconds")
    return seconds


def verify_typed_quality_gate(directory, readiness):
    """Bind this one product candidate to the independently frozen real diagnostic."""
    if directory is None:
        raise ValueError("Current typed real quality PASS gate required before product dispatch")
    directory = directory.resolve(strict=True)
    if not directory.is_relative_to(ROOT):
        raise ValueError("Quality gate must be an owned repository evidence directory")
    raw = (directory / "summary.json").read_bytes()
    value = json.loads(raw)
    policy = json.loads((directory / "actual-policy-and-locks.json").read_text())
    policy_digest = hashlib.sha256(json.dumps(
        {k: v for k, v in policy.items() if k != "policy_digest"}, ensure_ascii=False,
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    source = ROOT / "services/runtime/src/runtime/rag/faithfulness_typed_record_v1.py"
    if (
        hashlib.sha256(raw).hexdigest() != readiness.get("quality_gate_summary_sha256")
        or value.get("diagnostic_id") != "WB26-RAG-TYPED-RECORD-D04"
        or value.get("status") != "PASS_DIAGNOSTIC_ONLY"
        or value.get("native_source_cases") != 40
        or value.get("policy_source_sha256") != hashlib.sha256(source.read_bytes()).hexdigest()
        or policy.get("version") != "typed-record-canonical-nli-v1"
        or policy.get("schema") != "local-rag-typed-record-nli-evaluation-v1"
        or policy.get("policy_revision") != 1
        or policy.get("policy_digest") != policy_digest
        or type(value.get("results")) is not list or len(value["results"]) != 40
        or any(row.get("verdict_matches") is not True or type(row.get("actual_pass")) is not bool
               or row.get("actual_pass") is not row.get("expected_pass")
               or row.get("policy_digest") != policy_digest for row in value["results"])
    ):
        raise ValueError("Original real typed quality gate or current source differs; no dispatch")
    return {"summary_sha256": hashlib.sha256(raw).hexdigest(), "policy_digest": policy["policy_digest"]}


def collect_original_run_evidence(evidence, fixture_info, credentials, environment):
    """Read original Runs before fixture teardown, including unknown previews.

    Never starts or resumes a Run, retries inference, or repairs old archives.
    Authenticated reads of this owner's loopback Runtime are strictly bounded.
    """
    live_path = evidence / "case" / "live.json"
    if not live_path.exists():
        return {"state": "no_original_live_receipt", "runs": []}
    original = live_path.read_bytes()
    live = json.loads(original)
    ids = set()
    planning = {}

    def visit(value):
        if isinstance(value, dict):
            packet = value.get("semantic_managed_request_v1")
            if isinstance(packet, dict) and isinstance(packet.get("binding"), dict):
                bound = packet["binding"]
                bundle = bound.get("bundle")
                scope = bundle.get("scope") if isinstance(bundle, dict) else None
                rid = packet.get("run_id")
                if (
                    isinstance(rid, str)
                    and re.fullmatch(r"run_[a-f0-9]{20,32}", rid)
                    and bound.get("phase") == "planning"
                    and isinstance(scope, dict)
                    and scope.get("user_id") == "alice"
                    and all(
                        isinstance(bound.get(k), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", bound[k]) for k in ("session_id", "turn_id")
                    )
                    and isinstance(scope.get("tenant_id"), str)
                    and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", scope["tenant_id"])
                    and isinstance(bound.get("operator_role"), str)
                    and re.fullmatch(r"[A-Z_]{1,32}", bound["operator_role"])
                ):
                    planning[rid] = {
                        "session_id": bound["session_id"],
                        "turn_id": bound["turn_id"],
                        "tenant_id": scope["tenant_id"],
                        "role": bound["operator_role"],
                    }
            for key, item in value.items():
                if key in {"run_id", "parent_run_id", "child_run_id"} and isinstance(item, str):
                    if re.fullmatch(r"run_[a-f0-9]{20,32}", item):
                        ids.add(item)
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(live)
    runtime = fixture_info["runtime"].rstrip("/")
    if urlsplit(runtime).hostname != "127.0.0.1":
        raise ValueError("Only the original owned loopback Runtime accepted")
    token = credentials["alice"]
    tokens = [v for v in credentials.values() if isinstance(v, str)]
    directory = evidence / "owner-readonly-run-evidence"
    directory.mkdir(mode=0o700)
    result = {
        "state": "collected",
        "source_live_sha256": hashlib.sha256(original).hexdigest(),
        "runs": [],
        "business_writes": 0,
        "model_dispatches": 0,
        "origin": "owned authenticated reads; private planning via owned Console signed inspect, not attestation",
    }
    deadline = time.monotonic() + 30
    with httpx.Client(timeout=httpx.Timeout(10, connect=2), trust_env=False, follow_redirects=False) as client:
        for rid in sorted(ids)[:32]:
            if time.monotonic() >= deadline:
                result["state"] = "bounded_partial"
                break
            item = {"run_id": rid, "reads": []}
            if rid in planning:
                owner = planning[rid]
                console = fixture_info["console"].rstrip("/")
                if urlsplit(console).hostname != "127.0.0.1":
                    raise ValueError("Only the original owned loopback Console accepted")
                try:
                    response = client.get(
                        console + "/builder/semantic/sessions/" + owner["session_id"] + "/turns/" + owner["turn_id"] + "/runtime-evidence",
                        headers={
                            "X-AI-User-Token": token,
                            "X-Console-User": "alice",
                            "X-Console-Tenant": owner["tenant_id"],
                            "X-Console-Role": owner["role"],
                        },
                    )
                    raw = response.text
                    safe = redact(raw, environment, tokens)
                    if response.status_code != 200 or safe != raw:
                        result["state"] = "bounded_partial"
                    name = rid + "-owned-planning.txt"
                    with (directory / name).open("x") as out:
                        out.write(safe)
                    item["reads"].append(
                        {
                            "kind": "owned-planning",
                            "status": response.status_code,
                            "file": name,
                            "sha256": hashlib.sha256(safe.encode()).hexdigest(),
                            "redacted": safe != raw,
                        }
                    )
                except (OSError, httpx.HTTPError) as exc:
                    item["reads"].append({"kind": "owned-planning", "failure_type": type(exc).__name__})
                    result["state"] = "bounded_partial"
                result["runs"].append(item)
                continue
            for suffix, label in (("", "run"), ("/events", "events")):
                try:
                    response = client.get(runtime + "/v1/runs/" + rid + suffix, headers={"Authorization": "Bearer " + token})
                    raw = response.text
                    safe = redact(raw, environment, tokens)
                    if response.status_code != 200 or safe != raw:
                        result["state"] = "bounded_partial"
                    name = rid + "-" + label + ".txt"
                    with (directory / name).open("x") as out:
                        out.write(safe)
                    item["reads"].append(
                        {
                            "kind": label,
                            "status": response.status_code,
                            "file": name,
                            "sha256": hashlib.sha256(safe.encode()).hexdigest(),
                            "redacted": safe != raw,
                        }
                    )
                except (OSError, httpx.HTTPError) as exc:
                    item["reads"].append({"kind": label, "failure_type": type(exc).__name__})
                    result["state"] = "bounded_partial"
            result["runs"].append(item)
    (directory / "index.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def collect_owned_native_failures(evidence, info, credentials, environment):
    """Preserve bounded opt-in diagnostics only for this original target Run."""
    raw = info.get("private_diagnostics_dir")
    if not raw:
        return {"state": "not_enabled", "files": []}
    directory = Path(raw)
    temporary = Path(info["temporary"])
    if directory.is_symlink() or not directory.resolve().is_relative_to(temporary.resolve()):
        raise ValueError("Diagnostic directory outside original fixture")
    live = json.loads((evidence / "case/live.json").read_text())
    rid = live.get("run_id")
    if not isinstance(rid, str) or re.fullmatch(r"run_[a-f0-9]{20,32}", rid) is None:
        return {"state": "no_original_target_run", "files": []}
    policy = live.get("mount", {}).get("generation", {}).get("policy")
    if policy not in {"bounded-cited-chat-json-v3", "bounded-cited-chat-json-14b-v4"}:
        return {"state": "no_original_diagnostic_policy", "files": []}
    result = {"state": "collected", "files": [], "business_writes": 0, "model_dispatches": 0}
    output = evidence / "owner-native-failure-evidence"
    output.mkdir(mode=0o700)
    for path in sorted(directory.glob("builder-failure-*.json"))[:16]:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 32768:
            continue
        text = path.read_text()
        value = json.loads(text)
        if (value.get("target_run_id") != rid or value.get("subject") != "human:alice"
                or value.get("tenant_id") != "default"
                or value.get("generation_contract") != policy):
            continue
        safe = redact(text, environment, list(credentials.values()))
        with (output / path.name).open("x") as handle:
            handle.write(safe)
        result["files"].append({"file": path.name, "sha256": hashlib.sha256(safe.encode()).hexdigest(),
                                "redacted_by_owner": safe != text})
    (output / "index.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def failure_hold(*, seconds, evidence, case_id, ready, fixture, fixture_info, summary):
    """Keep only this existing fixture alive; never dispatch any continuation."""
    receipt_path = evidence / "case" / "live.json"
    if seconds == 0 or not receipt_path.exists():
        return
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes)
    if (
        receipt.get("case_id") != case_id
        or receipt.get("plan_save_debug_pass") is not True
        or receipt.get("fixture_sha256") != hashlib.sha256(ready.read_bytes()).hexdigest()
        or summary.get("status") != "DRIVER_FAILED"
        or fixture.poll() is not None
    ):
        return
    # The existing fixture lease is an additional hard cap, never refreshed.
    lease = datetime.fromisoformat(fixture_info["expires_at"].replace("Z", "+00:00")).timestamp()
    duration = min(seconds, max(0, lease - time.time()))
    cutoff = time.time() + duration
    deadline = time.monotonic() + duration
    control = {
        "protocol": "weekly-builder-failure-hold-v1",
        "state": "holding_original_fixture",
        "case_id": case_id,
        "ready_private_path": str(ready),
        "receipt_path": str(receipt_path),
        "original_receipt_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
        "fixture_sha256": receipt.get("fixture_sha256"),
        "deadline_utc": datetime.fromtimestamp(cutoff, UTC).isoformat(),
        "hold_seconds_cap": seconds,
        "deadline_extendable": False,
        "automatic_continuation": False,
        "accepts_commands": False,
    }
    control_path = evidence / "control.json"
    control_path.write_text(json.dumps(control, indent=2) + "\n")
    summary["failure_hold"] = {"entered": True, "deadline_utc": control["deadline_utc"], "automatic_continuation": False}
    try:
        while time.monotonic() < deadline and fixture.poll() is None:
            time.sleep(min(1, max(0, deadline - time.monotonic())))
    finally:
        control["state"] = "hold_ended_cleanup_required"
        control_path.write_text(json.dumps(control, indent=2) + "\n")


def main():
    from ai_contract import builder_semantic_extract_v9 as semantic

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    execution = parser.add_mutually_exclusive_group()
    execution.add_argument("--execute-case", choices=CASES)
    execution.add_argument("--execute-public-form", action="store_true")
    for mode in MAINLINE_MODES:
        execution.add_argument("--execute-" + mode.replace("_", "-"), action="store_true")
    parser.add_argument("--public-native-gate", type=Path)
    parser.add_argument("--quality-native-gate", type=Path)
    parser.add_argument("--case-readiness", type=Path)
    parser.add_argument("--failure-hold-seconds", type=bounded_hold_seconds, default=0)
    parser.add_argument("--phase", choices=["full", "plan-save-debug"], default="full")
    parser.add_argument("--playwright-module", type=Path)
    args = parser.parse_args()
    mode = next((name for name in MAINLINE_MODES if getattr(args, "execute_" + name)), None)
    public_form = args.execute_public_form or mode is not None
    if public_form and args.phase != "full":
        raise ValueError("Public form validation requires its frozen full phase")
    selected_case = PUBLIC_CASE if public_form else args.execute_case or DEFAULT_PREPARED_CASE
    selected_driver = PUBLIC_DRIVER if public_form else DRIVER
    if mode is not None:
        selected_case, filename, marker_folder, enabled_variable, variable_prefix = MAINLINE_MODES[mode]
        selected_driver = "apps/console-web/tests/browser/" + filename
    if args.evidence.exists():
        raise ValueError("Refusing to overwrite a product owner evidence directory")
    # Preparation never loads credentials, starts processes or consumes the case.
    if not args.execute_case and not public_form:
        print(
            json.dumps(
                {
                    "status": "PREPARED_ONLY",
                    "case": selected_case,
                    "phase": args.phase,
                    "protocol": semantic.PROTOCOL,
                    "contract_digest": semantic.contract_digest(),
                    "requires": "explicit execute-case, current public native v9 PASS, independent driver gate",
                }
            )
        )
        return 0
    if args.public_native_gate is None:
        raise ValueError("Current public native v9 PASS gate required")
    gate_dir = args.public_native_gate.resolve()
    gate = json.loads((gate_dir / "summary.json").read_text())
    frozen = json.loads((gate_dir / "frozen-input.json").read_text())
    public_provider = json.loads((gate_dir / "provider-preflight.json").read_text())
    if (
        gate.get("status") != "BOUND_PUBLIC_ENGINEERING_PREVIEW"
        or public_provider.get("provider_declaration", {}).get("tool_choice") != NAMED_CHOICE
        or gate.get("model_dispatch_count") != 1
        or gate.get("runtime_inspect_origin_verified") is not True
        or frozen.get("protocol") != semantic.PROTOCOL
        or frozen.get("contract_digest") != semantic.contract_digest()
    ):
        raise ValueError("Current signed native v9 public preview PASS required")
    if args.case_readiness is None:
        raise ValueError("Independent safe case readiness manifest required")
    readiness = json.loads(args.case_readiness.read_text())

    def scoped_path(value):
        path = (ROOT / value).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError("Readiness path must be within the repository")
        return path

    driver_path = scoped_path(readiness["driver_path"])
    criteria_path = scoped_path(readiness["criteria_path"])
    marker_path = scoped_path(readiness["marker_path"])
    expected_marker = (
        ROOT
        / "docs/evidence/weekly-builder-20261110"
        / (marker_folder if mode is not None else "public-form-q01" if public_form else "c-txt-" + selected_case[-3:].lower())
        / "original-dispatch-marker.json"
    )
    if (
        readiness.get("case_id") != selected_case
        or readiness.get("protocol") != "weekly-c-owner-readiness-v1"
        or readiness.get("semantic_protocol") != semantic.PROTOCOL
        or readiness.get("contract_digest") != semantic.contract_digest()
        or readiness.get("attempts_count") != 0
        or driver_path != ROOT / selected_driver
        or hashlib.sha256(driver_path.read_bytes()).hexdigest() != readiness.get("driver_sha256")
        or hashlib.sha256(criteria_path.read_bytes()).hexdigest() != readiness.get("criteria_sha256")
        or marker_path != expected_marker
        or marker_path.exists()
        or any(not isinstance(readiness.get(k), str) or len(readiness[k]) != 64 for k in ("input_sha256", "oracle_sha256"))
    ):
        raise ValueError("Independent frozen case readiness changed; no dispatch allowed")

    def check_public_dependencies():
        if not public_form:
            return
        dependencies = readiness.get("dependency_sha256")
        if mode in {"local_rag06", "local_rag07", "local_rag08"}:
            verify_typed_quality_gate(args.quality_native_gate, readiness)
        required_helpers = ({RAG_HELPER, RAG_TYPED_HELPER} if mode in {"local_rag06", "local_rag07", "local_rag08"}
                            else {RAG_HELPER, RAG_V4_HELPER} if mode == "local_rag05"
                            else {RAG_HELPER, RAG_V3_HELPER} if mode == "local_rag04"
                            else {RAG_HELPER} if mode in {"local_rag", "local_rag_v2", "local_rag03"}
                            else {PUBLIC_HELPER})
        if (
            not isinstance(dependencies, dict)
            or set(dependencies) != required_helpers
            or any(not isinstance(value, str) or len(value) != 64 for value in dependencies.values())
            or any(hashlib.sha256(scoped_path(name).read_bytes()).hexdigest() != value for name, value in dependencies.items())
        ):
            raise ValueError("Public independent receipt validator changed; no dispatch allowed")
        if PUBLIC_HELPER in dependencies and (
            dependencies[PUBLIC_HELPER] != hashlib.sha256((ROOT / PUBLIC_HELPER).read_bytes()).hexdigest()
        ):
            raise ValueError("Public independent receipt validator changed; no dispatch allowed")

    check_public_dependencies()
    args.evidence.mkdir(parents=True, mode=0o700)
    summary = {
        "case_id": selected_case,
        "phase": args.phase,
        "protocol": semantic.PROTOCOL,
        "status": "STARTING",
        "business_mutations_by_owner": 0,
        "planning_retries": 0,
        "public_native_gate": str(gate_dir),
        "owner_cleanup": False,
        "physical_remote_stop_verified": False,
        "case_scope": mode or ("public form engineering, not blind NL admission" if public_form else "original frozen independent NL case"),
    }

    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    fixture = driver = None
    info = {}
    environment = {}
    credentials = {}
    tokens = []
    with tempfile.TemporaryDirectory(prefix="weekly-product-owner-") as private_name:
        private = Path(private_name)
        private.chmod(0o700)
        ready, fixture_log, ui_log = (private / name for name in ("ready.json", "fixture.log", "ui.log"))
        try:
            load_model_env(ROOT / ".env.local")
            environment = dict(os.environ)
            environment.update(
                CONSOLE_BUILDER_SEMANTIC_VERSION=semantic.PROTOCOL,
                RUNTIME_BUILDER_SEMANTIC_PROTOCOL=semantic.PROTOCOL,
                RUNTIME_BUILDER_MANAGED="1",
                BUILDER_MANAGED_RUNTIME="0",
                BUILDER_PLANNING_RAG_CONTEXT="0",
                R2_BUILDER_CANCEL_FAULT="0",
                R2_BUILDER_CONVERSATION="1",
                R2_BUILDER_TOOLS_PROFILE="1",
                R2_BUILDER_SKILLS_PROFILE="1",
                R2_FIXTURE_LIFETIME_SECONDS="2400",
                R2_GOVERNED_REPLAY_INFO=str(ready),
            )
            environment.pop("R2_FIXTURE_STOP_AT", None)
            if mode in {"local_rag04", "local_rag05", "local_rag06", "local_rag07", "local_rag08"}:
                environment["RUNTIME_BUILDER_LOCAL_DIAGNOSTICS"] = "1"
            # Resolve through the same console createRequire boundary as verify_s12_browser.
            module = args.playwright_module
            if module is None:
                resolution = subprocess.run(  # noqa: S603 - fixed local module resolution, no shell
                    [
                        NODE,
                        "--input-type=module",
                        "-e",
                        "import {createRequire} from 'node:module';console.log(createRequire(process.argv[1]).resolve('playwright'));",
                        str(ROOT / "apps/console-web/package.json"),
                    ],
                    cwd=ROOT,
                    env=environment,
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=10,
                )
                module = Path(resolution.stdout.strip())
            module = module.resolve(strict=True)
            if not module.is_file():
                raise ValueError("Installed Playwright module file required")
            with fixture_log.open("wb") as out:
                fixture = subprocess.Popen(  # noqa: S603 - fixed owned fixture, no shell
                    [NODE, "scripts/start_r2_governed_replay_fixture.mjs"],
                    cwd=ROOT,
                    env=environment,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    umask=0o077,
                )
            deadline = time.monotonic() + 100
            while not ready.exists():
                if fixture.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Owned product fixture readiness unavailable")
                time.sleep(0.1)
            if stat.S_IMODE(ready.stat().st_mode) != 0o600:
                raise RuntimeError("Private ready metadata must be mode0600")
            info = json.loads(ready.read_text())
            for name in ("url", "runtime", "console"):
                if urlsplit(info[name]).hostname != "127.0.0.1":
                    raise ValueError("Non-loopback owned fixture refused")
            credentials = json.loads(Path(info["tokens"]).read_text())
            tokens = [v for v in credentials.values() if isinstance(v, str)]
            with httpx.Client(timeout=15, trust_env=False, follow_redirects=False) as client:
                headers = {"Authorization": "Bearer " + credentials["alice"]}
                response = client.get(info["runtime"] + "/v1/builder/semantic-managed-provider", headers=headers)
                response.raise_for_status()
                provider = response.json()
                if (
                    provider.get("semantic_protocol") != semantic.PROTOCOL
                    or provider.get("provider_declaration", {}).get("tool_choice") != NAMED_CHOICE
                    or provider.get("semantic_contract_digest") != semantic.contract_digest()
                    or provider.get("agent_version") != "semantic-builder-v9-planning"
                    or provider.get("egress_allowed") is not True
                    or provider.get("provider_request_sent") is not False
                    or provider.get("provider_declaration", {}).get("max_output_tokens") != 512
                ):
                    raise RuntimeError("Exact noninference v9 provider preflight failed")
                response = client.get(info["runtime"] + "/v1/builder/model-profiles", headers=headers)
                response.raise_for_status()
                if response.json().get("available") is not True:
                    raise RuntimeError("Current target model profile unavailable")
            summary["provider_preflight"] = provider
            environment.update(
                WEEKLY_BUILDER_V6_INDEPENDENT_LIVE="1",
                WEEKLY_PRODUCT_LANE=selected_case,
                WEEKLY_PRODUCT_CASE=selected_case,
                WEEKLY_PRODUCT_BROWSER_APPROVED="1",
                WEEKLY_PRODUCT_PHASE=args.phase,
                H8_FIXTURE_INFO=str(ready),
                H8_BUILDER_EVIDENCE=str(args.evidence / "case"),
                S12_BROWSER_URL=info["url"],
                S12_RUNTIME_URL=info["runtime"],
                S12_TEST_TOKEN_FILE=info["tokens"],
                PLAYWRIGHT_MODULE=module.as_uri(),
            )
            for enabled in ["WEEKLY_BUILDER_PUBLIC_FORM_LIVE", *(entry[3] for entry in MAINLINE_MODES.values())]:
                environment[enabled] = "0"
            if public_form and mode is None:
                environment.update(
                    WEEKLY_BUILDER_PUBLIC_FORM_LIVE="1",
                    WEEKLY_PUBLIC_FORM_CRITERIA=str(criteria_path),
                    WEEKLY_PUBLIC_FORM_MARKER=str(marker_path),
                )
            if mode is not None:
                environment.update(
                    {
                        enabled_variable: "1",
                        variable_prefix + "_CRITERIA": str(criteria_path),
                        variable_prefix + "_MARKER": str(marker_path),
                    }
                )
            if (
                hashlib.sha256(driver_path.read_bytes()).hexdigest() != readiness["driver_sha256"]
                or hashlib.sha256(criteria_path.read_bytes()).hexdigest() != readiness["criteria_sha256"]
                or marker_path.exists()
            ):
                raise RuntimeError("Independent gate changed during fixture startup; no case dispatched")
            check_public_dependencies()
            browser_environment = {
                k: v for k, v in environment.items() if not k.startswith("RUNTIME_EXTERNAL_") and k != "EGRESS_ALLOWLIST"
            }
            # Driver owns immutable input/oracle, no-overwrite case directory and wx dispatch marker.
            with ui_log.open("wb") as out:
                driver = subprocess.Popen(  # noqa: S603 - fixed approved driver, no shell
                    [NODE, "--test", selected_driver],
                    cwd=ROOT,
                    env=browser_environment,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    umask=0o077,
                )
                summary["driver_exit_code"] = driver.wait(timeout=1250)
            summary["status"] = "DRIVER_FINISHED" if summary["driver_exit_code"] == 0 else "DRIVER_FAILED"
            try:
                summary["original_run_evidence"] = collect_original_run_evidence(args.evidence, info, credentials, environment)
            except (OSError, ValueError, KeyError) as exc:
                summary["original_run_evidence"] = {"state": "unavailable", "failure_type": type(exc).__name__}
            if summary["status"] == "DRIVER_FAILED":
                failure_hold(
                    seconds=args.failure_hold_seconds,
                    evidence=args.evidence,
                    case_id=selected_case,
                    ready=ready,
                    fixture=fixture,
                    fixture_info=info,
                    summary=summary,
                )
        except KeyboardInterrupt:
            summary.update(status="INTERRUPTED", failure_type="KeyboardInterrupt")
        except Exception as exc:
            summary.update(status="FAIL", failure_type=type(exc).__name__)
        finally:
            # Never issue a business request here; unknown cases remain owned by original UI receipts.
            if "original_run_evidence" not in summary and info and credentials:
                try:
                    summary["original_run_evidence"] = collect_original_run_evidence(args.evidence, info, credentials, environment)
                except (OSError, ValueError, KeyError) as exc:
                    summary["original_run_evidence"] = {"state": "unavailable", "failure_type": type(exc).__name__}
            errors = []
            if mode in {"local_rag04", "local_rag05", "local_rag06", "local_rag07", "local_rag08"} and info and (args.evidence / "case/live.json").exists():
                try:
                    summary["original_native_failures"] = collect_owned_native_failures(args.evidence, info, credentials, environment)
                except Exception as exc:
                    summary["original_native_failures"] = {"state": "unavailable", "failure_type": type(exc).__name__}
            for label, proc in (("driver", driver), ("fixture", fixture)):
                if proc is None or proc.poll() is not None:
                    continue
                try:
                    proc.send_signal(signal.SIGINT)
                    try:
                        proc.wait(timeout=45)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        proc.wait(timeout=15)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    errors.append({"process": label, "error": type(exc).__name__})
            for name, source in (("fixture.log", fixture_log), ("ui.log", ui_log)):
                if source.exists():
                    (args.evidence / name).write_text(redact(source.read_text(errors="replace"), environment, tokens))
            ports = {}
            for name in ("url", "runtime", "console"):
                if name in info:
                    try:
                        ports[name] = closed(info[name])
                    except (OSError, ValueError):
                        ports[name] = False
            summary["owned_ports_closed"] = ports
            summary["services_cleanup"] = (
                bool(info) and len(ports) == 3 and all(ports.values()) and all(p is None or p.poll() is not None for p in (fixture, driver))
            )
            # Only remove paths directly returned by our owned fixture and under OS temp roots.
            removed = []
            for value in (info.get("temporary"), str(Path(info["tokens"]).parent) if info.get("tokens") else None):
                if value:
                    path = Path(value).resolve()
                    if (
                        summary["services_cleanup"]
                        and path.parent == Path(tempfile.gettempdir()).resolve()
                        and path.name.startswith(("r2-governed-replay-", "s12-workbench-"))
                    ):
                        shutil.rmtree(path, ignore_errors=True)
                        removed.append(not path.exists())
            summary["private_fixture_resources_removed"] = bool(info) and len(removed) == 2 and all(removed)
            browser_receipt = args.evidence / "case" / "browser-cleanup.json"
            summary["browser_cleanup"] = "unknown"
            if browser_receipt.exists():
                try:
                    cleanup = json.loads(browser_receipt.read_text())
                    if cleanup.get("case_id") == selected_case and all(
                        cleanup.get(k) is True for k in ("browser_closed", "contexts_closed", "physical_process_exit_verified")
                    ):
                        summary["browser_cleanup"] = "verified"
                        summary["profile_cleanup_evidence"] = cleanup.get("profile_cleanup_evidence")
                        summary["independent_profile_path_check"] = cleanup.get("independent_profile_path_check")
                except (ValueError, OSError):
                    pass
            summary["owner_cleanup"] = summary["services_cleanup"] and summary["browser_cleanup"] == "verified"
            summary["cleanup_errors"] = errors
            (args.evidence / "summary.json").write_text(
                redact(json.dumps(summary, ensure_ascii=False, indent=2), environment, tokens) + "\n"
            )
    control_path = args.evidence / "control.json"
    if control_path.exists():
        control = json.loads(control_path.read_text())
        control.update(state="closed", owner_cleanup=summary["owner_cleanup"])
        control_path.write_text(json.dumps(control, indent=2) + "\n")
    summary["private_owner_directory_removed"] = not private.exists()
    (args.evidence / "summary.json").write_text(redact(json.dumps(summary, ensure_ascii=False, indent=2), environment, tokens) + "\n")
    return 0 if summary["status"] == "DRIVER_FINISHED" and summary["owner_cleanup"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
