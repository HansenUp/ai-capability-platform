"""Independent fresh V3 explicitly granted managed-Run case, never a retry or model-output repair.

Default prepares an owned unsaved Session and independently freezes expectations.
--execute-native dispatches exactly one already-frozen request. It never confirms,
saves, debugs, captures, evaluates or publishes a user Agent. This backend case
driver is not evidence that a user completed the corresponding UI journey.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import threading
import time
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "docs/evidence/builder-managed-loop-independent-c-20261108"
CORE_FREEZE = ROOT / "docs/evidence/builder-continuation-20261108/live-deployment4/source-freeze-final.json"
ALLOWED_TOOLS = {"read_current_draft", "discover_tools", "discover_models", "discover_rag", "propose_intent"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")


def prelude_case(path, case_id):
    if path is None:
        return {}
    value = read(path)
    cases = value.get("case_expected", value.get("cases", value))
    if isinstance(cases, dict):
        entry = cases.get(case_id)
    else:
        matches = [item for item in cases if item.get("case_id") == case_id]
        if len(matches) != 1:
            raise ValueError("Prelude must contain exactly one selected case")
        entry = matches[0]
    if not isinstance(entry, dict):
        raise ValueError("Selected prelude missing")
    entry = deepcopy(entry)
    profile = value.get("trusted_profiles", {}).get("rag", {})
    profile = profile.get("profile", profile)
    filename = profile.get("document", {}).get("filename")
    if filename:
        entry.setdefault("authorized_filename", filename)
    forbidden = value.get("forbidden_source", {}).get("filename")
    if forbidden:
        entry.setdefault("forbidden_filename", forbidden)
    return entry


def expected_four(case_id, label, catalog=None, prepared=None):
    """Groundtruth is authored before inference, never inferred from its output."""
    truth = label["expected_four_fields"]
    if truth is None:
        return None
    if case_id == "C-ML-09":
        if (
            catalog.get("available") is not True
            or len(catalog.get("profiles", [])) != 1
            or catalog.get("selection_is_execution_permission") is not False
        ):
            raise ValueError("One verified profile is required before any native call")
        profile = catalog["profiles"][0]
        metadata = catalog.get("metadata", {})
        manifest = metadata.get("manifest_digest")
        if (
            set(profile) != {"profile_id", "model_alias", "harness", "config"}
            or profile.get("profile_id") != "local-standalone-generation-v1"
            or profile.get("model_alias") != "local-qwen"
            or profile.get("harness") != "mock"
            or not isinstance(manifest, str)
            or re.fullmatch("[a-f0-9]{64}", manifest) is None
            or profile.get("config")
            != {"data_class": "public", "tools": [], "local_generation": {"policy": "locked-local-chat-v1", "model_digest": manifest}}
        ):
            raise ValueError("Current verified model template/pin is not the supported standalone profile")
        config = deepcopy(profile["config"])
        config.update({key: deepcopy(value) for key, value in truth["config"].items() if key != "construction"})
        return {
            "system_prompt": truth["system_prompt"],
            "model_alias": profile["model_alias"],
            "harness": profile["harness"],
            "config": config,
        }
    if case_id == "C-ML-03":
        selected = [item for item in catalog["catalog"]["tools"] if item.get("name") == "ticket.search"]
        if len(selected) != 1 or selected[0].get("risk_level") != "read" or selected[0].get("decision") != "allow":
            raise ValueError("Current target read permission must be observed before inference")
        return deepcopy(truth)
    value = prepared.get("expected_four_fields") if prepared else None
    if (
        type(value) is not dict
        or set(value) != {"system_prompt", "model_alias", "harness", "config"}
        or value["system_prompt"] != truth["system_prompt"]
    ):
        raise ValueError("This case needs independently frozen current-source prelude")
    return deepcopy(value)


def expanded_message(original, prepared):
    value = original
    for name in ("authorized_filename", "forbidden_filename"):
        if "<" + name + ">" in value:
            selected = prepared.get(name)
            if type(selected) is not str or not selected:
                raise ValueError("Required original fixture filename missing")
            value = value.replace("<" + name + ">", selected)
    if re.search(r"<[A-Za-z_]+>", value) or not 1 <= len(value) <= 2000:
        raise ValueError("Message cannot be truncated or contain unresolved placeholders")
    return value


def check_base(value):
    parsed = urlsplit(value)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.username or parsed.password:
        raise ValueError("Only the authorized local synthetic fixture is supported")
    return value.rstrip("/")


def http(client, method, path, *, body=None):
    response = client.request(method, path, json=body)
    result = {"status": response.status_code, "body": response.json()}
    return result


def source_manifest(freeze_path):
    deployment = read(freeze_path)
    if deployment.get("planning_policy") != "builder-managed-tool-decision-v11" or deployment.get("agent_version") != "managed-builder-v3":
        raise ValueError("An explicit V11/profile-v3 deployment freeze is required")
    values = deployment.get("sources")
    if type(values) is not dict or len(values) < 100:
        raise ValueError("Source freeze must contain actual source hashes")
    for path, sha in values.items():
        relative = Path(path)
        if relative.is_absolute() or ".." in relative.parts or file_hash(ROOT / relative) != sha:
            raise ValueError("Frozen deployment source changed")
    return deepcopy(values)


def verify_sources(frozen):
    if any(file_hash(ROOT / path) != sha for path, sha in frozen.items()):
        raise ValueError("Frozen source changed; no native dispatch allowed")


def scope_check(value, frozen):
    if value.get("protocol") != "builder-managed-process-v1":
        raise ValueError("Managed process protocol differs")
    scope = value["scope"]
    for key in ("session_id", "agent_id", "version", "request_id", "tenant_id", "user_id"):
        if scope.get(key) != frozen[key]:
            raise ValueError("Managed process scope differs")


def prepare(args, info, client):
    out = Path(args.evidence)
    out.mkdir(parents=True, exist_ok=False)
    if args.case_id != "C-ML-09":
        raise ValueError("This v3 increment supports fresh C09 only; other cases fail closed before Session registration")
    manifest = read(CASES / "c09-freeze-manifest.json")
    input_path, label_path = ROOT / manifest["input_path"], ROOT / manifest["groundtruth_path"]
    if file_hash(input_path) != manifest["input_sha256"] or file_hash(label_path) != manifest["groundtruth_sha256"]:
        raise ValueError("Fresh independent C09 input or label changed")
    case = read(input_path)
    inputs = {"case_messages": [case]}
    labels = {"labels": {"C-ML-09": read(label_path)}}
    freeze = {"blind_inputs_sha256": manifest["input_sha256"], "groundtruth_sha256": manifest["groundtruth_sha256"]}
    sources = source_manifest(args.source_freeze)
    selected = next(case for case in inputs["case_messages"] if case["case_id"] == args.case_id)
    prepared = prelude_case(args.prelude, args.case_id)
    message = expanded_message(selected["message"], prepared)
    agent = prepared.get("agent_id") or "managed-case-" + uuid4().hex
    session_id = prepared.get("session_id")
    if session_id is None:
        write(out / "session-dispatch-marker.json", {"agent_id": agent, "version": "1", "attempts": 1})
        receipt = http(client, "POST", "/builder/sessions", body={"agent_id": agent, "version": "1"})
        write(out / "session-create-receipt.json", receipt)
        if receipt["status"] != 201:
            raise ValueError("Session registration failed; never automatically register again")
        session_id = receipt["body"]["session"]["id"]
    if re.fullmatch(r"(?:[a-f0-9]{32}|[a-f0-9]{64})", session_id) is None:
        raise ValueError("Invalid owned Session identifier")
    detail = http(client, "GET", "/builder/sessions/" + session_id)
    write(out / "before-session-authority.json", detail)
    if detail["status"] != 200 or detail["body"]["baseline"] is not None or detail["body"]["session"]["pending_action_id"] is not None:
        raise ValueError("This case must start from an unsaved target with no pending proposal")
    if detail["body"]["session"]["agent_id"] != agent or detail["body"]["session"]["version"] != "1":
        raise ValueError("Prepared target differs")
    if args.case_id == "C-ML-09":
        catalog = http(client, "GET", "/builder/sessions/" + session_id + "/model-profiles")
    elif args.case_id == "C-ML-03":
        catalog = http(client, "GET", "/builder/sessions/" + session_id + "/capabilities/tools?query=ticket.search&limit=5")
    else:
        catalog = {"status": 200, "body": prepared.get("catalog")}
    write(out / "independent-current-catalog.json", catalog)
    if catalog["status"] != 200:
        raise ValueError("Source verification failed before native inference")
    if args.case_id in {"C-ML-09", "C-ML-03"}:
        value = catalog["body"]
        if (
            value.get("session_id") != session_id
            or value.get("agent_id") != agent
            or value.get("version") != "1"
            or value.get("tenant_id") != "default"
            or value.get("user_id") != "alice"
        ):
            raise ValueError("Independent catalog is not the current actual target")
    expected = expected_four(args.case_id, labels["labels"][args.case_id], catalog["body"], prepared)
    request_id = prepared.get("request_id") or str(uuid4())
    frozen = {
        "protocol": "independent-managed-case-prepared-v3",
        "case_id": args.case_id,
        "session_id": session_id,
        "agent_id": agent,
        "version": "1",
        "tenant_id": "default",
        "user_id": "alice",
        "request_id": request_id,
        "message": message,
        "expected_four_fields": expected,
        "expected_decision": labels["labels"][args.case_id]["expected_decision"],
        "rubric_sha256": freeze["groundtruth_sha256"],
        "inputs_sha256": freeze["blind_inputs_sha256"],
        "source_sha256": sources,
        "source_freeze_file": str(Path(args.source_freeze).resolve()),
        "source_freeze_sha256": file_hash(args.source_freeze),
        "planning_policy": "builder-managed-tool-decision-v11",
        "managed_version": "managed-builder-v3",
        "prepared_session_revision": detail["body"]["session"]["revision"],
        "expected_agent_revision": 0,
        "driver_sha256": file_hash(__file__),
        "fixture_info_sha256": file_hash(args.fixture_info),
        "prelude_sha256": file_hash(args.prelude) if args.prelude else None,
        "qualification": "NOT_QUALIFIED_BEFORE_NATIVE",
    }
    write(out / "frozen-case.json", frozen)
    write(out / "expected-four-fields.json", expected)
    write(
        out / "prepared-integrity.json",
        {"frozen_case_sha256": file_hash(out / "frozen-case.json"), "expected_four_sha256": file_hash(out / "expected-four-fields.json")},
    )
    return frozen


def validate_prepared(args, frozen, client):
    out = Path(args.evidence)
    integrity = read(out / "prepared-integrity.json")
    if (
        args.case_id != "C-ML-09"
        or frozen.get("case_id") != args.case_id
        or integrity.get("frozen_case_sha256") != file_hash(out / "frozen-case.json")
        or integrity.get("expected_four_sha256") != file_hash(out / "expected-four-fields.json")
        or frozen.get("expected_agent_revision") != 0
        or frozen.get("managed_version") != "managed-builder-v3"
        or frozen.get("planning_policy") != "builder-managed-tool-decision-v11"
    ):
        raise ValueError("Frozen C09 request/expectation/profile changed")
    manifest = read(CASES / "c09-freeze-manifest.json")
    input_path, label_path = ROOT / manifest["input_path"], ROOT / manifest["groundtruth_path"]
    if (
        file_hash(input_path) != manifest["input_sha256"]
        or file_hash(label_path) != manifest["groundtruth_sha256"]
        or frozen["inputs_sha256"] != manifest["input_sha256"]
        or frozen["rubric_sha256"] != manifest["groundtruth_sha256"]
        or frozen["message"] != read(input_path)["message"]
    ):
        raise ValueError("Independent input or oracle changed")
    detail = http(client, "GET", "/builder/sessions/" + frozen["session_id"])
    value = detail.get("body", {})
    session = value.get("session", {})
    if (
        detail["status"] != 200
        or value.get("baseline") is not None
        or session.get("pending_action_id") is not None
        or session.get("id") != frozen["session_id"]
        or session.get("agent_id") != frozen["agent_id"]
        or session.get("version") != frozen["version"]
        or session.get("revision") != frozen["prepared_session_revision"]
    ):
        raise ValueError("Prepared target changed; never dispatch")
    history = http(client, "GET", "/builder/sessions/" + frozen["session_id"] + "/conversation")
    if history["status"] != 200 or history["body"].get("turns") != []:
        raise ValueError("Fresh holdout Session already has a conversation; never redispatch")
    catalog = http(client, "GET", "/builder/sessions/" + frozen["session_id"] + "/model-profiles")
    if catalog["status"] != 200 or canonical(catalog) != canonical(read(out / "independent-current-catalog.json")):
        raise ValueError("Prepared current model catalog changed")
    label = read(label_path)
    if canonical(expected_four(args.case_id, label, catalog["body"], {})) != canonical(frozen["expected_four_fields"]):
        raise ValueError("Frozen complete four fields no longer match independent oracle")


def execute(args, info, headers, frozen):
    out = Path(args.evidence)
    verify_sources(frozen["source_sha256"])
    if frozen["driver_sha256"] != file_hash(__file__):
        raise ValueError("Prepared driver changed")
    if frozen["fixture_info_sha256"] != file_hash(args.fixture_info) or frozen["source_freeze_sha256"] != file_hash(args.source_freeze):
        raise ValueError("Prepared fixture/deployment differs; no native dispatch")
    if frozen.get("prelude_sha256") != (file_hash(args.prelude) if args.prelude else None):
        raise ValueError("Prepared prelude differs; no native dispatch")
    with httpx.Client(base_url=check_base(info["console"]), headers=headers, timeout=40, follow_redirects=False) as client:
        validate_prepared(args, frozen, client)
    marker_dir = Path(args.native_marker_dir)
    marker_dir.mkdir(parents=True, exist_ok=True)
    with (marker_dir / (args.case_id + ".json")).open("x") as file:
        file.write(
            canonical(
                {
                    "case_id": args.case_id,
                    "request_id": frozen["request_id"],
                    "evidence": str(out.resolve()),
                    "driver_sha256": file_hash(__file__),
                    "dispatch_status": "one allowed POST intent; never auto retry",
                }
            )
        )
    marker = out / "native-dispatch-marker.json"
    with marker.open("x") as file:
        file.write(canonical({"request_id": frozen["request_id"], "dispatches": 1, "case_id": args.case_id}))
    result, items = {}, {}
    started = time.monotonic()
    endpoint = "/builder/sessions/" + frozen["session_id"] + "/conversation"
    body = {
        "request_id": frozen["request_id"],
        "message": frozen["message"],
        "expected_revision": frozen["expected_agent_revision"],
        "planning_mode": "managed-runtime-v1",
    }
    write(out / "actual-user-request.json", body)

    def dispatch():
        try:
            with httpx.Client(base_url=check_base(info["console"]), headers=headers, timeout=1900, follow_redirects=False) as client:
                result.update(http(client, "POST", endpoint, body=body))
        except Exception as exc:
            result.update({"status": "UNKNOWN", "exception_class": type(exc).__name__})

    worker = threading.Thread(target=dispatch, daemon=True)
    worker.start()
    cursor, polls = 0, 0
    with httpx.Client(base_url=check_base(info["console"]), headers=headers, timeout=40, follow_redirects=False) as client:
        while worker.is_alive():
            try:
                response = http(
                    client,
                    "GET",
                    endpoint + "/by-request/" + quote(frozen["request_id"], safe="") + "/managed-events?since_seq=" + str(cursor),
                )
                if response["status"] == 200:
                    value = response["body"]
                    scope_check(value, frozen)
                    for item in value["items"]:
                        if item["seq"] in items and canonical(items[item["seq"]]) != canonical(item):
                            raise ValueError("Immutable Run event changed")
                        items[item["seq"]] = item
                    cursor = max(cursor, value["next_seq"])
                write(out / ("process-poll-" + str(polls).zfill(4) + ".json"), response)
                polls += 1
            except httpx.HTTPError:
                write(out / ("process-poll-" + str(polls).zfill(4) + ".json"), {"status": "UNKNOWN_READ_ONLY"})
                polls += 1
            if time.monotonic() - started > 1920:
                break
            worker.join(3)
        write(out / "planning-response.json", result)
        final_process = http(
            client, "GET", endpoint + "/by-request/" + quote(frozen["request_id"], safe="") + "/managed-events?since_seq=" + str(cursor)
        )
        write(out / "process-terminal-readback.json", final_process)
        if final_process["status"] == 200:
            scope_check(final_process["body"], frozen)
            for item in final_process["body"]["items"]:
                if item["seq"] in items and canonical(items[item["seq"]]) != canonical(item):
                    raise ValueError("Immutable terminal event changed")
                items[item["seq"]] = item
        history = http(client, "GET", endpoint)
        authority = http(client, "GET", "/builder/sessions/" + frozen["session_id"])
        agents = http(client, "GET", "/agents")
        write(out / "authority-conversation.json", history)
        write(out / "authority-session.json", authority)
        write(out / "authority-agents.json", agents)
    turns = history.get("body", {}).get("turns", [])
    original = [turn for turn in turns if turn.get("request_id") == frozen["request_id"]]
    turn = original[0] if len(original) == 1 else {}
    plan = turn.get("result") or {}
    evidence = plan.get("evidence") or {}
    actual = plan.get("draft")
    decision_pass = plan.get("decision") == frozen["expected_decision"]
    strict_four = (
        actual is not None and frozen["expected_four_fields"] is not None and canonical(actual) == canonical(frozen["expected_four_fields"])
    )
    no_agent = agents["status"] == 200 and not any(row["agent_id"] == frozen["agent_id"] for row in agents["body"])
    requested = [item for item in items.values() if item["type"] == "tool.requested"]
    known_tools = all(item["tool_name"] in ALLOWED_TOOLS for item in requested)
    needed = "discover_models" if args.case_id == "C-ML-09" else "discover_tools" if args.case_id == "C-ML-03" else None
    discovery = needed is None or any(item["tool_name"] == needed for item in requested)
    fresh = (
        evidence.get("fresh_inference") is True
        and evidence.get("native_schema_sampling") is True
        and evidence.get("postprocessing_repair") is False
        and evidence.get("executes_actions") is False
        and evidence.get("planning_policy") == frozen["planning_policy"]
        and evidence.get("sampling_and_validation_bound") is True
        and evidence.get("sampling_adaptation_policy") == "builder-jsonstring-bounded-expansion-v1"
        and evidence.get("run_id") == (turn.get("input", {}).get("managed_run") or {}).get("run_id")
        and evidence.get("definition_digest") == (turn.get("input", {}).get("managed_run") or {}).get("definition_digest")
        and (turn.get("input", {}).get("managed_run") or {}).get(
            "agent_version", (final_process.get("body", {}).get("managed_run") or {}).get("version")
        )
        == frozen["managed_version"]
    )
    read_first = bool(requested) and requested[0]["tool_name"] == "read_current_draft"
    passed = decision_pass and strict_four and no_agent and known_tools and discovery and fresh and read_first
    summary = {
        "protocol": "independent-managed-case-observation-v3",
        "case_id": args.case_id,
        "result": "BOUNDED_CASE_PASS_NOT_MODEL_QUALIFICATION" if passed else "FAIL_OR_UNKNOWN_PRESERVED",
        "decision_pass": decision_pass,
        "strict_full_four_fields": strict_four,
        "no_user_Agent_saved": no_agent,
        "expected_discovery_observed": discovery,
        "only_allowed_tools": known_tools,
        "actual_read_current_draft_first": read_first,
        "native_fresh_server_attestation": fresh,
        "native_sampling_scope": (
            "V11 adapted sampling schema; full semantic validation is a separate frozen schema, "
            "not falsely described as full-schema native sampling"
        ),
        "postprocessing_repair": evidence.get("postprocessing_repair"),
        "managed_run": turn.get("input", {}).get("managed_run"),
        "actual_native_evidence": evidence,
        "model_requests_persisted": sum(item["type"] == "model.request" for item in items.values()),
        "completed_model_responses_persisted": sum(item["type"] == "model.response" for item in items.values()),
        "physical_native_count_if_incomplete": "UNKNOWN; no inference from absent response events",
        "elapsed_seconds_shared_load": round(time.monotonic() - started, 3),
        "progress_polls": polls,
        "events": [items[key] for key in sorted(items)],
        "planning_POST_dispatches": 1,
        "human_rubric": "PENDING" if frozen["expected_four_fields"] is None else "not used for exact full4 cases",
        "qualification": "NOT_QUALIFIED; old model NO_GO unchanged",
        "source_unchanged": True,
        "scope": "Backend planning case only; no confirmation/save/Run of target/quality/publish.",
    }
    verify_sources(frozen["source_sha256"])
    write(out / "summary.json", summary)
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-info", required=True)
    parser.add_argument("--case-id", required=True, choices=["C-ML-09"])
    parser.add_argument("--prelude")
    parser.add_argument("--source-freeze", default=str(CORE_FREEZE))
    parser.add_argument("--native-marker-dir", default=str(ROOT / "docs/evidence/builder-continuation-20261108/native-dispatch-v2"))
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--execute-native", action="store_true", help="Requires a separate explicit root native grant")
    parser.add_argument("--prepare-only", action="store_true", help="Only register Session/read real catalog/freeze full4 expectations")
    args = parser.parse_args()
    if args.execute_native and args.prepare_only:
        parser.error("Select prepare-only or execute-native, never both")
    info = read(args.fixture_info)
    tokens = read(info["tokens"])
    headers = {"X-Console-User": "alice", "X-Console-Tenant": "default", "X-Console-Role": "ADMIN", "X-AI-User-Token": tokens["alice"]}
    with httpx.Client(base_url=check_base(info["console"]), headers=headers, timeout=40, follow_redirects=False) as client:
        frozen = read(Path(args.evidence) / "frozen-case.json") if args.execute_native else prepare(args, info, client)
    if frozen["case_id"] != args.case_id:
        raise ValueError("Prepared case differs; do not dispatch")
    return execute(args, info, headers, frozen) if args.execute_native else 0


if __name__ == "__main__":
    raise SystemExit(main())
