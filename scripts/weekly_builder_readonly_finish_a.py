"""Read-only original-fixture final collector. No model, Run, business write or process signal."""
from __future__ import annotations

import argparse
import hashlib
import json
import stat
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixture-info", type=Path, required=True)
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    live_path = args.evidence / "case" / "live.json"
    original_bytes = live_path.read_bytes()
    live = json.loads(original_bytes)
    ready_bytes = args.fixture_info.read_bytes()
    if hashlib.sha256(ready_bytes).hexdigest() != live["fixture_sha256"]:
        raise ValueError("Original fixture metadata digest differs")
    if stat.S_IMODE(args.fixture_info.stat().st_mode) != 0o600:
        raise ValueError("Private fixture metadata must be mode0600")
    info = json.loads(ready_bytes)
    for key in ("url", "runtime", "console"):
        u = urlsplit(info[key])
        if u.scheme != "http" or u.hostname != "127.0.0.1" or u.username or u.password or u.query or u.fragment:
            raise ValueError("Only original loopback fixture allowed")
    secrets = json.loads(Path(info["tokens"]).read_bytes())
    token = secrets["alice"]
    secret_values = [v for v in secrets.values() if isinstance(v, str) and len(v) >= 8]
    sid, agent, reg, report = (live[k] for k in ("session_id", "agent_id", "regression_id", "report_id"))
    if live["case_id"] != "WB26-NL-MT02" or not all(isinstance(v, str) and v for v in (sid, agent, reg, report)):
        raise ValueError("Original MT02 identifiers unavailable; no replacement or dispatch allowed")
    args.output.mkdir(mode=0o700, parents=False, exist_ok=False)
    console = info["console"].rstrip("/")
    root = "/builder/sessions/" + quote(sid, safe="")
    paths = [("original-session", root), ("original-quality-state", root + "/quality/state"),
             ("original-regression", root + "/quality/regressions/" + quote(reg, safe="")),
             ("original-report", root + "/quality/regressions/" + quote(reg, safe="") + "/report-applicability"),
             ("original-agent-versions", "/agents")]
    for n, parent in enumerate(live.get("planning_runs", []), 1):
        paths.append(("original-planning-" + str(n), "/builder/semantic/sessions/" + quote(sid, safe="") + "/turns/" + quote(parent["turn_id"], safe="") + "/runtime-evidence"))
    summary = {"protocol": "weekly-builder-original-final-readonly-v1", "case_id": live["case_id"],
               "original_live_sha256_at_collection": hashlib.sha256(original_bytes).hexdigest(),
               "fixture_sha256": live["fixture_sha256"], "session_id": sid, "agent_id": agent,
               "regression_id": reg, "report_id": report, "requests": [], "business_writes": 0,
               "model_dispatches": 0, "process_signals": 0, "original_driver_status_not_overwritten": True}
    bodies = {}
    opener = build_opener(NoRedirect(), ProxyHandler({}))
    for name, path in paths:
        request = Request(console + path, method="GET", headers={"X-Console-User": "alice", "X-Console-Tenant": "default", "X-Console-Role": "ADMIN", "X-AI-User-Token": token})
        try:
            try:
                with opener.open(request, timeout=15) as response:
                    status_code, raw = response.status, response.read()
            except HTTPError as exc:
                status_code, raw = exc.code, exc.read()
            text = raw.decode("utf-8", errors="replace")
            safe = text
            for value in secret_values:
                safe = safe.replace(value, "[redacted-credential]")
            (args.output / (name + "-raw.txt")).write_text(safe)
            row = {"kind": name, "method": "GET", "path": path, "status": status_code,
                   "raw_sha256": hashlib.sha256(raw).hexdigest(), "credential_redacted": safe != text}
            summary["requests"].append(row)
            if safe != text:
                summary["security_violation"] = "credential_echo"
                break
            try:
                body = json.loads(text)
            except ValueError:
                row["json_valid"] = False
                continue
            bodies[name] = body
        except (OSError, URLError, TimeoutError) as exc:
            summary["requests"].append({"kind": name, "method": "GET", "path": path, "error_type": type(exc).__name__})
    baseline = bodies.get("original-session", {}).get("baseline") or {}
    envelope = bodies.get("original-report", {})
    actual_report = envelope.get("report") or {}
    version_rows = bodies.get("original-agent-versions", [])
    row = next((r for r in version_rows if r.get("agent_id") == agent and r.get("version") == "1"), {}) if isinstance(version_rows, list) else {}
    saved = live.get("saved", {})
    summary["final_checks"] = {
        "same_original_full4": all(k in saved and baseline.get(k) == saved[k] for k in ("system_prompt", "model_alias", "harness", "config")),
        "original_version_published": baseline.get("status") == "published",
        "original_report_matches": actual_report.get("report_id") == report and actual_report.get("regression_id") == reg,
        "original_report_publish_eligible": actual_report.get("publish_eligible") is True,
        "canary_withdrawn_to_zero": (row.get("canary") or {}).get("percent") == 0,
        "same_report_retained": row.get("eval_run_ref") == report,
        "all_original_reads_200": len(summary["requests"]) == len(paths) and all(r.get("status") == 200 for r in summary["requests"]),
    }
    summary["status"] = "READONLY_FINAL_STATE_VERIFIED" if all(summary["final_checks"].values()) and not summary.get("security_violation") else "READONLY_FINAL_STATE_PARTIAL"
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": summary["status"], "business_writes": 0, "model_dispatches": 0, "process_signals": 0}))
    return 0 if summary["status"] == "READONLY_FINAL_STATE_VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
