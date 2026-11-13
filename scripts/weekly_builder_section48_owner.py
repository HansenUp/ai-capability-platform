"""Own one frozen section48 UI case and disposable local signed fixture.

No business writes occur here. Only UI driver writes and explicit fixture faults
are authorized; independent owner GETs observe counters before cleanup.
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
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
DRIVER = "apps/console-web/tests/browser/weekly-builder-section48-dual-entry-live.test.mjs"
CASE = "SECTION48-DUAL-ENTRY-01"
CASES = {CASE: DRIVER, "SECTION48-DUAL-ENTRY-02": "apps/console-web/tests/browser/weekly-builder-section48-dual-entry-c02-live.test.mjs", "SECTION48-DUAL-ENTRY-03": "apps/console-web/tests/browser/weekly-builder-section48-dual-entry-c03-live.test.mjs", "SECTION48-DUAL-ENTRY-04": "apps/console-web/tests/browser/weekly-builder-section48-dual-entry-c04-live.test.mjs"}
NODE = shutil.which("node") or "/usr/local/bin/node"
HELPER = "scripts/section48_tools_browser_fixture.py"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def scoped(name):
    path = (ROOT / name).resolve()
    if not path.is_relative_to(ROOT) or not path.is_file():
        raise ValueError("section48 gate outside owned repository")
    return path


def redact(raw, secrets):
    for secret in secrets:
        if isinstance(secret, str) and len(secret) >= 8:
            raw = raw.replace(secret, "[redacted-credential]")
    raw = re.sub(r"Bearer[ \t]+[^\s\"'<>]+", "[redacted-bearer]", raw, flags=re.IGNORECASE)
    return re.sub(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])", "[redacted-jwt]", raw)


def cleanup_verified(summary):
    browser = summary.get("browser_cleanup")
    ports = summary.get("ports_closed")
    return (summary.get("status") == "DRIVER_FINISHED" and type(summary.get("driver_exit_code")) is int
            and summary["driver_exit_code"] == 0 and summary.get("services_cleanup") is True
            and summary.get("private_fixture_resources_removed") is True
            and summary.get("private_owner_directory_removed") is True and summary.get("cleanup_errors") == []
            and type(ports) is dict and set(ports) == {"url", "runtime", "console"} and all(v is True for v in ports.values())
            and type(browser) is dict and browser.get("case_id") == summary.get("case_id") and summary.get("case_id") in CASES
            and all(browser.get(k) is True for k in ("browser_closed", "contexts_closed", "physical_process_exit_verified")))


def stopped(url):
    parsed = urlparse(url)
    if parsed.hostname != "127.0.0.1":
        raise ValueError("only owned loopback ports allowed")
    try:
        with socket.create_connection((parsed.hostname, parsed.port), timeout=.3):
            return False
    except OSError:
        return True


def observe(evidence, info, secrets, label):
    source = info["section48_tools"]
    response = httpx.get(info["console"] + source["fault_path"],
                        headers={source["fault_header"]: source["fault_key"]}, timeout=10, follow_redirects=False)
    raw = response.text
    safe = redact(raw, secrets)
    path = evidence / (label + ".txt")
    with path.open("x", encoding="utf8") as stream:
        stream.write(safe)
    if safe != raw:
        raise ValueError("credential echo; redacted response retained")
    if response.status_code != 200:
        raise ValueError("original fixture counters unavailable")
    value = json.loads(raw)
    keys = ("runtime_runs_for_target", "tool_operations_for_target", "native_model_attempts", "gateway_invocation_attempts")
    if value.get("agent_id") != source["agent_id"] or any(type(value.get(k)) is not int or value[k] != 0 for k in keys):
        raise ValueError("section48 independent no-execution counters changed")
    return {"status": 200, "raw_sha256": sha(path), "value": value}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--readiness", type=Path)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--playwright-module", type=Path)
    parser.add_argument("--failure-hold-seconds", type=int, default=600)
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps({"status": "PREPARED_ONLY", "case_id": CASE, "model_budget": 0}))
        return 0
    if not 0 <= args.failure_hold_seconds <= 600:
        raise ValueError("bounded failure inspection required")
    if args.readiness is None or args.playwright_module is None:
        raise ValueError("independent readiness and existing Playwright are required")
    readiness = json.loads(scoped(args.readiness).read_text())
    case_id = readiness.get("case_id")
    driver_path = CASES.get(case_id)
    if driver_path is None:
        raise ValueError("unknown section48 frozen case")
    criteria_path = scoped(readiness["criteria_path"])
    criteria = json.loads(criteria_path.read_text())
    marker = (ROOT / readiness["marker_path"]).resolve()
    gate_path = scoped(readiness["environment_gate_path"])
    gate = json.loads(gate_path.read_text())
    def validate():
        if (readiness.get("protocol") != "section48-independent-real-ui-readiness-v1"
                or readiness.get("attempts_count") != 0 or readiness.get("native_budget") != 0
                or readiness.get("case_id") != case_id or readiness.get("driver_path") != driver_path
                or readiness.get("driver_sha256") != sha(ROOT / driver_path)
                or readiness.get("criteria_sha256") != sha(criteria_path)
                or readiness.get("environment_gate_sha256") != sha(gate_path)
                or criteria.get("case_id") != case_id or criteria.get("attempts_count") != 0 or criteria.get("native_budget") != 0
                or readiness.get("input_sha256") != criteria.get("input_sha256")
                or readiness.get("oracle_sha256") != criteria.get("oracle_sha256")
                or not readiness.get("source_sha256")
                or any(sha(scoped(name)) != value for name, value in readiness["source_sha256"].items())
                or not marker.is_relative_to(ROOT / "docs/evidence") or marker.exists()
                or marker != (ROOT / criteria["marker_path"]).resolve()
                or gate.get("helper_sha256") != sha(ROOT / HELPER)
                or gate.get("test_sha256") != sha(ROOT / "scripts/tests/test_section48_tools_fixture_b.py")
                or any(gate.get("result", {}).get(k) != v for k, v in {
                    "positive": 200, "schema_stale": 409, "revoked_binding": 403, "policy_unavailable": 502,
                    "native_calls": 0, "run_count": 0, "invoke_count": 0}.items())):
            raise ValueError("frozen section48 gate changed; no dispatch allowed")
    validate()
    evidence = args.evidence.resolve()
    if not evidence.is_relative_to(ROOT / "docs/evidence"):
        raise ValueError("evidence must remain in repository evidence directory")
    module = args.playwright_module.resolve()
    if not module.is_file():
        raise ValueError("existing Playwright module required")
    evidence.mkdir(parents=True, exist_ok=False)
    summary = {"case_id": case_id, "status": "STARTING", "business_mutations_by_owner": 0,
               "model_budget": 0, "old_cases_replayed": False, "cleanup_errors": []}
    fixture = driver = None
    info, secrets = {}, []
    with tempfile.TemporaryDirectory(prefix="section48-product-owner-") as temporary:
        private = Path(temporary)
        ready, fixture_log, driver_log = [private / name for name in ("ready.json", "fixture.log", "driver.log")]
        env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "LANG") if key in os.environ}
        env.update(R2_GOVERNED_REPLAY_INFO=str(ready), R2_FIXTURE_LIFETIME_SECONDS="2400",
                   R2_BUILDER_CONVERSATION="1", R2_BUILDER_TOOLS_PROFILE="1", R2_SECTION48_TOOLS_PROFILE="1",
                   R2_SECTION48_AGENT_ID=criteria["input"]["agent_id"])
        try:
            with fixture_log.open("wb") as log:
                fixture = subprocess.Popen([NODE, "scripts/start_r2_governed_replay_fixture.mjs"],  # noqa: S603 - fixed owned fixture
                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            deadline = time.monotonic() + 80
            while not ready.is_file():
                if fixture.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("section48 owned fixture readiness unavailable")
                time.sleep(.1)
            info = json.loads(ready.read_text())
            if any(urlparse(info[k]).hostname != "127.0.0.1" for k in ("url", "runtime", "console")):
                raise ValueError("non-loopback fixture refused")
            credentials = json.loads(Path(info["tokens"]).read_text())
            secrets = [v for v in credentials.values() if isinstance(v, str)] + [info["section48_tools"]["fault_key"]]
            if info["section48_tools"]["agent_id"] != criteria["input"]["agent_id"]:
                raise ValueError("original fixed fixture target changed")
            summary["independent_before"] = observe(evidence, info, secrets, "owner-before-counters")
            validate()
            env.update(WEEKLY_BUILDER_SECTION48_DUAL_ENTRY_LIVE="1", WEEKLY_SECTION48_DUAL_ENTRY_CRITERIA=str(criteria_path),
                       WEEKLY_SECTION48_DUAL_ENTRY_MARKER=str(marker), H8_FIXTURE_INFO=str(ready),
                       H8_BUILDER_EVIDENCE=str(evidence / "case"), S12_BROWSER_URL=info["url"],
                       S12_RUNTIME_URL=info["runtime"], S12_TEST_TOKEN_FILE=info["tokens"], PLAYWRIGHT_MODULE=module.as_uri())
            with driver_log.open("wb") as log:
                driver = subprocess.Popen([NODE, "--test", driver_path], cwd=ROOT, env=env,  # noqa: S603 - fixed frozen driver
                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                summary["driver_exit_code"] = driver.wait(timeout=390)
            summary["status"] = "DRIVER_FINISHED" if summary["driver_exit_code"] == 0 else "DRIVER_FAILED"
            if summary["status"] == "DRIVER_FINISHED":
                live = json.loads((evidence / "case/live.json").read_text())
                if (live.get("case_id") != case_id or live.get("status") != criteria["oracle"]["status"]
                        or live.get("criteria_sha256") != sha(criteria_path) or live.get("fixture_sha256") != sha(ready)
                        or live.get("agent_id") != criteria["input"]["agent_id"]
                        or len(live.get("writes", [])) != 6 or len(live.get("faults", [])) != 2):
                    raise ValueError("original section48 business receipt incomplete")

            summary["independent_after"] = observe(evidence, info, secrets, "owner-after-counters")
            if summary["status"] == "DRIVER_FAILED" and args.failure_hold_seconds:
                (evidence / "failure-hold.json").write_text(json.dumps({
                    "state": "holding_original_fixture", "seconds": args.failure_hold_seconds,
                    "no_new_business_authorized": True}) + "\n")
                deadline = time.monotonic() + args.failure_hold_seconds
                while time.monotonic() < deadline and fixture.poll() is None:
                    if (evidence / "release-owned-hold").exists():
                        break
                    time.sleep(.5)
        except KeyboardInterrupt:
            summary.update(status="INTERRUPTED")
        except Exception as exc:
            summary.update(status="FAIL", failure_type=type(exc).__name__)
        finally:
            for label, process in (("driver", driver), ("fixture", fixture)):
                if process is not None and process.poll() is None:
                    try:
                        process.send_signal(signal.SIGINT)
                        try:
                            process.wait(timeout=20)
                        except subprocess.TimeoutExpired:
                            process.terminate()
                            process.wait(timeout=10)
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        summary["cleanup_errors"].append({"process": label, "error": type(exc).__name__})
            for name, source in (("fixture.log", fixture_log), ("driver.log", driver_log)):
                if source.exists():
                    (evidence / name).write_text(redact(source.read_text(errors="replace"), secrets))
            summary["ports_closed"] = {k: stopped(info[k]) for k in ("url", "runtime", "console") if k in info}
            summary["services_cleanup"] = bool(info) and len(summary["ports_closed"]) == 3 and all(summary["ports_closed"].values())
            summary["private_fixture_resources_removed"] = (bool(info) and not Path(info["tokens"]).parent.exists()
                and not Path(info["temporary"]).exists())
            browser_cleanup = evidence / "case/browser-cleanup.json"
            summary["browser_cleanup"] = json.loads(browser_cleanup.read_text()) if browser_cleanup.exists() else None
    summary["private_owner_directory_removed"] = not private.exists()
    (evidence / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: summary.get(k) for k in ("status", "driver_exit_code", "services_cleanup")}))
    return 0 if cleanup_verified(summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
