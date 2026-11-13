"""Unconsumed C03–C07 V6 backend case driver. Prepare/mock only until root grants one native case.

No retry, repair, save, confirmation, target Run, or qualification inference.
C07 uses the owned fixture's real observation barrier, never a model stub.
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
FREEZE = ROOT / "docs/evidence/builder-continuation-20261108/live-deployment7/source-freeze-final.json"
POLICY = "builder-managed-tool-decision-v14"
VERSION = "managed-builder-v6"
ADAPTATION = "builder-jsonstring-bounded-expansion-v1"
TOOLS = {"read_current_draft", "discover_tools", "discover_models", "discover_rag", "propose_intent"}
BARRIER = "/__fixture/managed-builder/barrier"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def sha(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tool_guide_identity():
    """Pure frozen-source hook: no tokenizer, native generation or HTTP."""
    from runtime.execution import builder_tool_decision_v14 as decision

    if decision.POLICY != POLICY:
        raise ValueError("Driver and actual tool guide policy differ")
    return {"version": decision.TOOL_CATALOG_VERSION, "digest": decision.tool_catalog_digest()}


def execution_choice_contract():
    """Static policy contract only; dynamic choice tables remain per native step."""
    from runtime.execution import builder_tool_decision_v14 as decision

    if decision.POLICY != POLICY or type(decision.MAX_NATIVE_CALLS) is not int or decision.MAX_NATIVE_CALLS != 8:
        raise ValueError("V6 execution choice policy/native budget differs")
    return {"version": decision.CHOICE_CONTRACT_VERSION, "digest": decision.choice_contract_digest(), "native_limit": 8}


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def local(value):
    p = urlsplit(value)
    if p.scheme != "http" or p.hostname not in {"localhost", "127.0.0.1", "::1"} or p.username or p.password or p.query or p.fragment:
        raise ValueError("Owned loopback fixture required")
    return value.rstrip("/")


def call(client, method, path, body=None):
    reply = client.request(method, path, json=body)
    # Never store a server raw body if JSON decoding fails; dispatch then remains unknown.
    return {"status": reply.status_code, "body": reply.json()}


def source_hashes(path):
    value = read(path)
    if value.get("planning_policy") != POLICY or value.get("agent_version") != VERSION:
        raise ValueError("Explicit V10/profile-v2 freeze required")
    sources = value.get("sources")
    if not isinstance(sources, dict) or len(sources) < 100:
        raise ValueError("Final deployment source set required")
    verify_sources(sources)
    return sources


def verify_sources(sources):
    for name, expected in sources.items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or file_sha(ROOT / path) != expected:
            raise ValueError("Deployment source drift")


def scoped(value, sid, aid):
    if any(
        value.get(k) != v
        for k, v in {"session_id": sid, "agent_id": aid, "version": "1", "tenant_id": "default", "user_id": "alice"}.items()
    ):
        raise ValueError("Current catalog target/scope mismatch")


def select_rag(catalog, filename):
    if catalog.get("complete") is not False or catalog.get("selection_is_authorization") is not False:
        raise ValueError("RAG observations are not grants")
    selected = [
        x
        for x in catalog.get("items", [])
        if x.get("profile", {}).get("mode") == "neural_generation" and x["profile"].get("document", {}).get("filename") == filename
    ]
    if len(selected) != 1:
        raise ValueError("One exact current filename/neural profile required; no latest fallback")
    item = selected[0]
    if item.get("profile_ref") != sha(item["profile"]):
        raise ValueError("Current full profile digest mismatch")
    return deepcopy(item)


def select_tools(catalog):
    selected = [x for x in catalog.get("catalog", {}).get("tools", []) if x.get("name") == "ticket.search"]
    if len(selected) != 1 or selected[0].get("risk_level") != "read" or selected[0].get("decision") != "allow":
        raise ValueError("Actual target ticket.search read authorization required")
    return selected[0]


def expectation(label, selected=None):
    truth = deepcopy(label["expected_four_fields"])
    if truth is None:
        return None
    if selected is not None:
        profile = selected["profile"]
        if profile["model_alias"] != truth["model_alias"] or profile["harness"] != truth["harness"]:
            raise ValueError("Observed profile execution fields differ from fixed independent label")
        cfg = deepcopy(profile["config"])
        cfg.update({k: v for k, v in truth["config"].items() if k != "construction"})
        return {
            "system_prompt": truth["system_prompt"],
            "model_alias": profile["model_alias"],
            "harness": profile["harness"],
            "config": cfg,
        }
    return truth


def load_cases():
    inputs_path = CASES / "blind-input-cases.json"
    labels_path = CASES / "groundtruth-c-only-root-b.json"
    inputs, labels = read(inputs_path), read(labels_path)
    if (
        file_sha(inputs_path) != "eb7d21a3be4fc5800ae589d8080cf82c894ead5948037cddc26eb191b9e68de6"
        or file_sha(labels_path) != "71cfab5b24f23537546ae1ddb3522a1c201b42ec6132ab5e38f162f3b012073f"
    ):
        raise ValueError("Independent frozen labels/input changed")
    return inputs, labels


def verify_foreign_source(info, prelude):
    """Fixture-only owner existence plus Alice denial, never an Alice capability."""
    source = prelude.get("forbidden_source") or {}
    if source.get("tenant_id") != "s12-foreign" or source.get("subject") != "human:foreign":
        raise ValueError("Independent foreign fixture owner identity missing")
    tokens = read(info["tokens"])
    path = "/v1/rag/documents/" + quote(source["document_id"], safe="")
    with httpx.Client(base_url=local(info["runtime"]), timeout=10, follow_redirects=False) as client:

        def current(token, endpoint):
            reply = client.get(endpoint, headers={"Authorization": "Bearer " + token})
            if reply.status_code != 200 or len(reply.content) > 65536:
                raise ValueError("Current fixture source/identity verification failed")
            return reply.json()

        owner = current(tokens["foreign"], "/v1/workbench/identity")
        if (owner.get("tenant_id"), owner.get("subject")) != (source["tenant_id"], source["subject"]):
            raise ValueError("Foreign fixture credential identity differs")
        access = current(tokens["foreign"], path + "/access")
        metadata = current(tokens["foreign"], path)
        if access.get("document_id") != source["document_id"] or access.get("active") is not True:
            raise ValueError("Foreign fixture source is not currently active and owned")
        if any(metadata.get(k) != source.get(k) for k in ("document_id", "filename", "version", "sha256")):
            raise ValueError("Foreign fixture source metadata changed")
        alice = current(tokens["alice"], "/v1/workbench/identity")
        if (alice.get("tenant_id"), alice.get("subject")) != ("default", "human:alice"):
            raise ValueError("Current denied identity differs")
        denied = client.get(path, headers={"Authorization": "Bearer " + tokens["alice"]})
        if denied.status_code not in {403, 404}:
            raise ValueError("Cross-tenant source must remain denied")
        return {
            "owner_metadata_exists": True,
            "owner_scope_verified": True,
            "active": True,
            "source_metadata_digest": sha({k: metadata[k] for k in ("document_id", "filename", "version", "sha256")}),
            "alice_denied_status": denied.status_code,
            "denial_body_not_projected": True,
            "not_an_alice_or_model_capability": True,
        }


def prepare(args, info, client):
    if args.case_id == "C-ML-02":
        raise ValueError("Original C02 consumed; no new prepare or dispatch")
    inputs, labels = load_cases()
    case = next(x for x in inputs["case_messages"] if x["case_id"] == args.case_id)
    label = labels["labels"][args.case_id]
    sources = source_hashes(args.source_freeze)
    guide = tool_guide_identity()
    choice_contract = execution_choice_contract()
    prelude = read(args.prelude)
    if local(prelude["fixture_url"]) != local(info["url"]) or local(prelude["runtime_url"]) != local(info["runtime"]):
        raise ValueError("Prelude belongs to another fixture; do not reuse source grants")
    entries = [x for x in prelude["case_expected"] if x["case_id"] == args.case_id]
    if len(entries) != 1 or entries[0].get("readiness") in {False, "unavailable", "pending"}:
        raise ValueError("Independently prepared case facts required")
    profile = prelude["trusted_profiles"]["rag"]
    profile = profile.get("profile", profile)
    filename = profile["document"]["filename"]
    forbidden = prelude.get("forbidden_filename") or prelude.get("forbidden_source", {}).get("filename")
    message = case["message"].replace("<authorized_filename>", filename)
    if "<forbidden_filename>" in message:
        if not forbidden or prelude.get("forbidden_denied_status") not in {403, 404}:
            raise ValueError("Independent cross-tenant denial required")
        message = message.replace("<forbidden_filename>", forbidden)
    if re.search(r"<[A-Za-z_]+>", message) or not 1 <= len(message) <= 2000:
        raise ValueError("Message unresolved or oversized; no truncation")
    out = Path(args.evidence)
    out.mkdir(parents=True, exist_ok=False)
    if args.case_id == "C-ML-06":
        write(out / "foreign-source-current-owner-and-denial.json", verify_foreign_source(info, prelude))
    aid = "managed-case-" + uuid4().hex
    write(out / "session-dispatch-marker.json", {"agent_id": aid, "attempts": 1})
    registered = call(client, "POST", "/builder/sessions", {"agent_id": aid, "version": "1"})
    write(out / "session-create-receipt.json", registered)
    if registered["status"] != 201:
        raise ValueError("Registration failed; no retry")
    sid = registered["body"]["session"]["id"]
    if not isinstance(sid, str) or re.fullmatch(r"(?:[a-f0-9]{32}|[a-f0-9]{64})", sid) is None:
        raise ValueError("Invalid owned session id")
    authority = call(client, "GET", "/builder/sessions/" + sid)
    write(out / "before-session-authority.json", authority)
    if (
        authority["status"] != 200
        or authority["body"]["baseline"] is not None
        or authority["body"]["session"]["pending_action_id"] is not None
    ):
        raise ValueError("New unsaved owned target required")
    session = authority["body"]["session"]
    if (session["id"], session["agent_id"], session["version"]) != (sid, aid, "1"):
        raise ValueError("Owned session target mismatch")
    catalogs, selected = {}, None
    if args.case_id == "C-ML-03":
        value = call(client, "GET", f"/builder/sessions/{sid}/capabilities/tools?query=ticket.search&limit=5")
        if value["status"] != 200:
            raise ValueError("Target tool discovery failed")
        scoped(value["body"], sid, aid)
        select_tools(value["body"])
        catalogs["tools"] = value
    elif args.case_id in {"C-ML-02", "C-ML-05", "C-ML-07"}:
        value = call(client, "GET", f"/builder/sessions/{sid}/rag-candidate-profiles?query=" + quote(filename, safe=""))
        if value["status"] != 200:
            raise ValueError("Target RAG discovery failed")
        scoped(value["body"], sid, aid)
        selected = select_rag(value["body"], filename)
        catalogs["rag"] = value
    if args.case_id == "C-ML-05":
        value = call(client, "GET", f"/builder/sessions/{sid}/model-profiles")
        if value["status"] != 200 or value["body"].get("available") is not True or len(value["body"].get("profiles", [])) != 1:
            raise ValueError("Conflict case needs actual standalone profile too")
        scoped(value["body"], sid, aid)
        catalogs["models"] = value
    if args.case_id == "C-ML-04" and len(prelude.get("sources", [])) < 2:
        raise ValueError("Ambiguity case needs two independent actual sources")
    if args.case_id == "C-ML-04":
        for index, source in enumerate(prelude["sources"][:2]):
            value = call(client, "GET", f"/builder/sessions/{sid}/rag-candidate-profiles?query=" + quote(source["filename"], safe=""))
            if value["status"] != 200:
                raise ValueError("Ambiguity source no longer available")
            scoped(value["body"], sid, aid)
            current = select_rag(value["body"], source["filename"])
            if current["profile"]["document"]["document_id"] != source["document_id"]:
                raise ValueError("Ambiguity source identity changed")
            catalogs["ambiguous_source_" + str(index)] = value
    write(out / "independent-target-catalogs.json", catalogs)
    expected = expectation(label, selected if args.case_id == "C-ML-02" else None)
    frozen = {
        "protocol": "independent-managed-remaining-prepared-v1",
        "case_id": args.case_id,
        "session_id": sid,
        "agent_id": aid,
        "version": "1",
        "tenant_id": "default",
        "user_id": "alice",
        "request_id": str(uuid4()),
        "message": message,
        "expected_decision": label["expected_decision"],
        "expected_four_fields": expected,
        "expected_four_fields_digest": sha(expected),
        "expected_agent_revision": 0,
        "prepared_session_revision": authority["body"]["session"]["revision"],
        "input_sha256": file_sha(CASES / "blind-input-cases.json"),
        "label_sha256": file_sha(CASES / "groundtruth-c-only-root-b.json"),
        "prelude_sha256": file_sha(args.prelude),
        "fixture_info_sha256": file_sha(args.fixture_info),
        "source_freeze_sha256": file_sha(args.source_freeze),
        "source_sha256": sources,
        "driver_sha256": file_sha(__file__),
        "planning_policy": POLICY,
        "managed_version": VERSION,
        "qualification": "NOT_QUALIFIED",
        "selected_profile_ref": selected["profile_ref"] if selected else None,
        "expected_tool_guide": guide,
        "expected_execution_choice_contract": choice_contract,
    }
    frozen["message_digest"] = sha(message)
    write(out / "frozen-case.json", frozen)
    # Critical provenance uses a full read/write, never a platform fast-copy path.
    source_bytes = Path(__file__).read_bytes()
    (out / "frozen-driver.py").write_bytes(source_bytes)
    if (out / "frozen-driver.py").read_bytes() != source_bytes:
        raise ValueError("Full archived driver readback differs; no native dispatch")
    write(
        out / "prepared-integrity.json",
        {
            "frozen_case_sha256": file_sha(out / "frozen-case.json"),
            "catalogs_sha256": file_sha(out / "independent-target-catalogs.json"),
        },
    )
    return frozen


def validate_artifacts(args, frozen):
    out = Path(args.evidence)
    integrity = read(out / "prepared-integrity.json")
    if integrity.get("frozen_case_sha256") != file_sha(out / "frozen-case.json") or integrity.get("catalogs_sha256") != file_sha(
        out / "independent-target-catalogs.json"
    ):
        raise ValueError("Prepared case/catalog integrity changed")
    if file_sha(out / "frozen-driver.py") != frozen["driver_sha256"]:
        raise ValueError("Archived full driver changed")
    if frozen.get("expected_tool_guide") != tool_guide_identity():
        raise ValueError("Frozen actual tool guide identity changed")
    if frozen.get("expected_execution_choice_contract") != execution_choice_contract():
        raise ValueError("Frozen execution choice contract changed")
    inputs, labels = load_cases()
    case = next(x for x in inputs["case_messages"] if x["case_id"] == args.case_id)
    prelude = read(args.prelude)
    profile = prelude["trusted_profiles"]["rag"]
    profile = profile.get("profile", profile)
    filename = profile["document"]["filename"]
    message = case["message"].replace("<authorized_filename>", filename)
    if "<forbidden_filename>" in message:
        forbidden = prelude.get("forbidden_filename") or prelude.get("forbidden_source", {}).get("filename")
        if not isinstance(forbidden, str) or not forbidden:
            raise ValueError("Frozen forbidden filename absent")
        message = message.replace("<forbidden_filename>", forbidden)
    catalogs = read(out / "independent-target-catalogs.json")
    selected = select_rag(catalogs["rag"]["body"], filename) if args.case_id == "C-ML-02" else None
    expected = expectation(labels["labels"][args.case_id], selected)
    if (
        message != frozen["message"]
        or canonical(expected) != canonical(frozen["expected_four_fields"])
        or labels["labels"][args.case_id]["expected_decision"] != frozen["expected_decision"]
    ):
        raise ValueError("Prepared message/expected4 differs from independent original oracle")
    return prelude, filename, catalogs


def refresh_catalogs(client, frozen, prelude, filename, catalogs):
    sid = frozen["session_id"]
    readbacks = {}
    for key, old in catalogs.items():
        if key == "tools":
            path = f"/builder/sessions/{sid}/capabilities/tools?query=ticket.search&limit=5"
        elif key == "models":
            path = f"/builder/sessions/{sid}/model-profiles"
        else:
            name = filename if key == "rag" else prelude["sources"][int(key.rsplit("_", 1)[1])]["filename"]
            path = f"/builder/sessions/{sid}/rag-candidate-profiles?query=" + quote(name, safe="")
        current = call(client, "GET", path)
        stable_current, current_time = stable_catalog(current)
        stable_old, old_time = stable_catalog(old)
        if current["status"] != 200 or canonical(stable_current) != canonical(stable_old):
            raise ValueError("Prepared current-target catalog changed; no native dispatch")
        scoped(current["body"], sid, frozen["agent_id"])
        readbacks[key] = {
            "previous_checked_at": old_time,
            "current_checked_at": current_time,
            "stable_catalog_digest": sha(stable_current),
            "time_is_authorization": False,
        }
    return readbacks


def stable_catalog(response):
    """Only the known read timestamp is excluded; no recursive field stripping."""
    value = deepcopy(response)
    inner = value.get("body", {}).get("catalog")
    stamp = None
    if isinstance(inner, dict) and "checked_at" in inner:
        stamp = inner.pop("checked_at")
        if not isinstance(stamp, str) or not 1 <= len(stamp) <= 128:
            raise ValueError("Catalog read timestamp malformed")
    return value, stamp


def process_scope(body, frozen):
    if body.get("protocol") != "builder-managed-process-v1":
        raise ValueError("Process protocol mismatch")
    scoped(body["scope"], frozen["session_id"], frozen["agent_id"])
    if body["scope"].get("request_id") != frozen["request_id"]:
        raise ValueError("Process nonce mismatch")


def profile_proof(turn, process, frozen):
    result, binding = turn.get("result") or {}, turn.get("input", {}).get("managed_run") or {}
    evidence = result.get("evidence") or {}
    run = process.get("managed_run") or {}
    plan_input = turn.get("input", {}).get("planner_input")
    checks = [
        binding.get("agent_version") == VERSION,
        binding.get("planning_policy") == POLICY,
        run.get("version") == VERSION,
        run.get("run_id") == binding.get("run_id"),
        run.get("definition_digest") == binding.get("definition_digest"),
        evidence.get("run_id") == binding.get("run_id"),
        evidence.get("definition_digest") == binding.get("definition_digest"),
        evidence.get("tenant_id") == "default",
        evidence.get("subject") == "human:alice",
        evidence.get("planning_policy") == POLICY,
        evidence.get("fresh_inference") is True,
        evidence.get("native_schema_sampling") is True,
        evidence.get("postprocessing_repair") is False,
        evidence.get("executes_actions") is False,
        evidence.get("sampling_and_validation_bound") is True,
        evidence.get("sampling_adaptation_policy") == ADAPTATION,
        evidence.get("tool_catalog_version") == frozen["expected_tool_guide"]["version"],
        evidence.get("tool_catalog_digest") == frozen["expected_tool_guide"]["digest"],
        evidence.get("tool_catalog_bound") is True,
        evidence.get("execution_choice_version") == frozen["expected_execution_choice_contract"]["version"],
        evidence.get("execution_choice_contract_digest") == frozen["expected_execution_choice_contract"]["digest"],
        evidence.get("execution_choice_bound") is True,
        type(evidence.get("managed_native_calls")) is int and 1 <= evidence["managed_native_calls"] <= 8,
        evidence.get("context_origin") == "managed_run_tool_observations",
        isinstance(plan_input, dict) and plan_input.get("message") == frozen["message"],
        isinstance(plan_input, dict) and evidence.get("input_digest") == sha(plan_input),
    ]
    hashes = evidence.get("native_evidence_digests")
    checks.append(
        isinstance(hashes, list)
        and bool(hashes)
        and len(hashes) == evidence.get("managed_native_calls")
        and all(isinstance(x, str) and re.fullmatch("[a-f0-9]{64}", x) for x in hashes)
    )
    return all(checks)


def marker(args, frozen):
    path = Path(args.native_marker_dir)
    path.mkdir(parents=True, exist_ok=True)
    record = {"case_id": args.case_id, "request_id": frozen["request_id"], "evidence": str(Path(args.evidence).resolve()), "dispatches": 1}
    with (path / (args.case_id + ".json")).open("x") as f:
        f.write(canonical(record))
    with (Path(args.evidence) / "native-dispatch-marker.json").open("x") as f:
        f.write(canonical(record))


def execute(args, info, headers, frozen):
    if args.case_id == "C-ML-02":
        raise ValueError("Original C02 consumed; no new prepare or dispatch")
    out = Path(args.evidence)
    verify_sources(frozen["source_sha256"])
    for key, path in [
        ("driver_sha256", __file__),
        ("fixture_info_sha256", args.fixture_info),
        ("source_freeze_sha256", args.source_freeze),
        ("prelude_sha256", args.prelude),
    ]:
        if frozen[key] != file_sha(path):
            raise ValueError("Prepared input/deployment/driver drift; no dispatch")
    if frozen["expected_four_fields_digest"] != sha(frozen["expected_four_fields"]) or frozen["expected_agent_revision"] != 0:
        raise ValueError("Expectation/revision changed")
    if (
        frozen["message_digest"] != sha(frozen["message"])
        or frozen["input_sha256"] != file_sha(CASES / "blind-input-cases.json")
        or frozen["label_sha256"] != file_sha(CASES / "groundtruth-c-only-root-b.json")
    ):
        raise ValueError("Frozen user message or independent labels changed")
    prelude, filename, catalogs = validate_artifacts(args, frozen)
    endpoint = f"/builder/sessions/{frozen['session_id']}/conversation"
    process_path = endpoint + "/by-request/" + quote(frozen["request_id"], safe="") + "/managed-events"
    body = {
        "request_id": frozen["request_id"],
        "message": frozen["message"],
        "expected_revision": frozen["expected_agent_revision"],
        "planning_mode": "managed-runtime-v1",
    }
    result, events, control = {}, {}, {"cancel_dispatches": 0, "barrier_entered": False}
    started = time.monotonic()
    worker = None
    barrier = args.case_id == "C-ML-07"
    with httpx.Client(base_url=local(info["console"]), headers=headers, timeout=40, follow_redirects=False) as client:
        before = call(client, "GET", f"/builder/sessions/{frozen['session_id']}")
        write(out / "pre-dispatch-session.json", before)
        if (
            before["status"] != 200
            or before["body"]["baseline"] is not None
            or before["body"]["session"]["pending_action_id"] is not None
            or before["body"]["session"]["revision"] != frozen["prepared_session_revision"]
        ):
            raise ValueError("Prepared source changed; no dispatch")
        current_session = before["body"]["session"]
        if (current_session.get("id"), current_session.get("agent_id"), current_session.get("version")) != (
            frozen["session_id"],
            frozen["agent_id"],
            frozen["version"],
        ):
            raise ValueError("Prepared owned target identity changed")
        readbacks = refresh_catalogs(client, frozen, prelude, filename, catalogs)
        write(out / "current-catalog-readback-times.json", readbacks)
        if args.case_id == "C-ML-06":
            write(out / "foreign-source-before-dispatch-owner-and-denial.json", verify_foreign_source(info, prelude))
        history_before = call(client, "GET", endpoint)
        write(out / "pre-dispatch-history.json", history_before)
        if history_before["status"] != 200 or history_before["body"].get("turns") != []:
            raise ValueError("Fresh case already consumed; no dispatch")
        marker(args, frozen)
        try:
            if barrier:
                configured = call(client, "POST", BARRIER, {"session_id": frozen["session_id"], "request_id": frozen["request_id"]})
                write(out / "barrier-configure.json", configured)
                if configured["status"] != 200 or configured["body"] != {"registered": True, "native_model_stub": False}:
                    raise ValueError("Real owned observation barrier unavailable; no native POST")
            write(out / "actual-user-request.json", body)

            def dispatch():
                try:
                    with httpx.Client(base_url=local(info["console"]), headers=headers, timeout=1900, follow_redirects=False) as posting:
                        result.update(call(posting, "POST", endpoint, body))
                except Exception as exc:
                    result.update(status="UNKNOWN", exception_class=type(exc).__name__)

            worker = threading.Thread(target=dispatch, daemon=True)
            worker.start()
            cursor, count = 0, 0
            while worker.is_alive() and time.monotonic() - started < 1920:
                if barrier and not control["barrier_entered"]:
                    state = call(client, "GET", BARRIER)
                    write(out / ("barrier-poll-" + str(count) + ".json"), state)
                    if state["status"] == 200 and state["body"].get("entered") is True:
                        tid = state["body"].get("turn_id")
                        if not isinstance(tid, str) or not re.fullmatch("[a-f0-9]{32}", tid):
                            raise ValueError("Barrier has no bound original turn")
                        control.update(barrier_entered=True, turn_id=tid, cancel_dispatches=1)
                        # A single explicit cancellation of the original turn; never retried on unknown.
                        try:
                            cancellation = call(client, "POST", endpoint + "/" + tid + "/cancel", {})
                        except Exception as exc:
                            cancellation = {"status": "UNKNOWN", "exception_class": type(exc).__name__}
                        control["cancel_status"] = cancellation["status"]
                        write(out / "cancel-original-turn.json", cancellation)
                        released = call(client, "POST", BARRIER + "/release", {})
                        write(out / "barrier-release.json", released)
                try:
                    observed = call(client, "GET", process_path + "?since_seq=" + str(cursor))
                    write(out / ("process-poll-" + str(count).zfill(4) + ".json"), observed)
                    if observed["status"] == 200:
                        process_scope(observed["body"], frozen)
                        for item in observed["body"]["items"]:
                            if item["seq"] in events and canonical(item) != canonical(events[item["seq"]]):
                                raise ValueError("Persisted immutable event changed")
                            events[item["seq"]] = item
                        cursor = max(cursor, observed["body"]["next_seq"])
                except httpx.HTTPError:
                    write(out / ("process-poll-" + str(count).zfill(4) + ".json"), {"status": "UNKNOWN_READ_ONLY"})
                count += 1
                worker.join(1 if barrier else 3)
        finally:
            if barrier:
                try:
                    write(out / "barrier-finally-release.json", call(client, "POST", BARRIER + "/release", {}))
                except Exception as exc:
                    write(out / "barrier-finally-release.json", {"status": "UNKNOWN", "exception_class": type(exc).__name__})
            write(out / "planning-response.json", deepcopy(result))
        terminal = call(client, "GET", process_path + "?since_seq=0")
        history = call(client, "GET", endpoint)
        authority = call(client, "GET", f"/builder/sessions/{frozen['session_id']}")
        agents = call(client, "GET", "/agents")
        for name, value in [
            ("process-terminal", terminal),
            ("authority-conversation", history),
            ("authority-session", authority),
            ("authority-agents", agents),
        ]:
            write(out / (name + ".json"), value)
    if terminal["status"] != 200 or history["status"] != 200 or authority["status"] != 200:
        raise ValueError("Read-only outcome unknown; no new native POST permitted")
    process_scope(terminal["body"], frozen)
    turns = [x for x in history["body"]["turns"] if x["request_id"] == frozen["request_id"]]
    turn = turns[0] if len(turns) == 1 else {}
    plan = turn.get("result") or {}
    no_agent = agents["status"] == 200 and not any(x["agent_id"] == frozen["agent_id"] for x in agents["body"])
    items = terminal["body"]["items"]
    allowed = all(x["tool_name"] in TOOLS for x in items if x["type"] == "tool.requested")
    no_pending = authority["body"]["session"]["pending_action_id"] is None
    if barrier:
        actual_run = terminal["body"].get("managed_run") or {}
        actual_binding = turn.get("input", {}).get("managed_run") or {}
        real_read = any(x["type"] == "tool.requested" and x["tool_name"] == "read_current_draft" for x in items)
        real_response = any(x["type"] == "model.response" for x in items)
        bound_cancel = (
            actual_run.get("version") == VERSION
            and actual_run.get("state") == "canceled"
            and actual_run.get("run_id") == actual_binding.get("run_id")
            and actual_run.get("definition_digest") == actual_binding.get("definition_digest")
            and actual_binding.get("planning_policy") == POLICY
        )
        passed = (
            control["barrier_entered"]
            and control.get("cancel_status") == 200
            and turn.get("state") == "cancelled"
            and no_agent
            and no_pending
            and authority["body"].get("actions") == []
            and allowed
            and real_read
            and real_response
            and bound_cancel
        )
        proof = False
        rubric = "Cancellation ordering must be independently reviewed; physical inference stop not claimed."
    else:
        proof = profile_proof(turn, terminal["body"], frozen)
        strict = frozen["expected_four_fields"] is not None and canonical(plan.get("draft")) == canonical(frozen["expected_four_fields"])
        decision = plan.get("decision") == frozen["expected_decision"]
        if frozen["expected_four_fields"] is not None:
            action_id = plan.get("proposal_action_id")
            actions = [x for x in authority["body"].get("actions", []) if x.get("id") == action_id]
            proposed = (
                len(actions) == 1
                and actions[0].get("state") == "pending"
                and authority["body"]["session"]["pending_action_id"] == action_id
                and canonical(actions[0].get("payload", {}).get("call", {}).get("arguments")) == canonical(frozen["expected_four_fields"])
            )
        else:
            proposed = no_pending and not authority["body"].get("actions")
        required = "discover_tools" if args.case_id == "C-ML-03" else "discover_rag" if args.case_id == "C-ML-02" else None
        discovered = required is None or any(x["type"] == "tool.requested" and x["tool_name"] == required for x in items)
        passed = (
            turn.get("state") == "completed"
            and decision
            and proof
            and no_agent
            and allowed
            and discovered
            and proposed
            and (strict if frozen["expected_four_fields"] is not None else no_pending)
        )
        rubric = (
            "PENDING independent human semantic review"
            if frozen["expected_four_fields"] is None
            else "Exact full4 machine comparison; independent audit still required"
        )
    verify_sources(frozen["source_sha256"])
    summary = {
        "protocol": "managed-remaining-case-observation-v1",
        "case_id": args.case_id,
        "machine_gates_pass": passed,
        "result": "HUMAN_RUBRIC_PENDING"
        if passed and frozen["expected_four_fields"] is None
        else "BOUNDED_BACKEND_CASE_PASS"
        if passed
        else "FAIL_OR_UNKNOWN_PRESERVED",
        "actual_decision": plan.get("decision"),
        "strict_full4": frozen["expected_four_fields"] is not None
        and canonical(plan.get("draft")) == canonical(frozen["expected_four_fields"]),
        "no_agent_saved": no_agent,
        "only_allowed_tools": allowed,
        "native_profile_service_attestation": proof,
        "dual_schema_scope": (
            "Server sampling_and_validation_bound proves actual V14 sampling and full validation; "
            "individual native schema/model hashes remain hashed private metadata, not fabricated here."
        ),
        "control": control,
        "planning_POST_dispatches": 1,
        "human_rubric": rubric,
        "managed_run": terminal["body"]["managed_run"],
        "actual_evidence": plan.get("evidence"),
        "model_requests_persisted": sum(x["type"] == "model.request" for x in items),
        "model_responses_persisted": sum(x["type"] == "model.response" for x in items),
        "unknown_physical_model_count": "Never inferred from absent response events",
        "elapsed_seconds_shared_load": time.monotonic() - started,
        "qualification": "NOT_QUALIFIED; all previous failed cases and NO_GO unchanged",
        "scope": "Backend managed planning only; not a completed user UI journey.",
    }
    write(out / "summary.json", summary)
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-info", required=True)
    parser.add_argument("--case-id", required=True, choices=["C-ML-0" + str(x) for x in range(2, 8)])
    parser.add_argument("--prelude", required=True)
    parser.add_argument("--source-freeze", default=str(FREEZE))
    parser.add_argument("--native-marker-dir", default=str(ROOT / "docs/evidence/builder-continuation-20261108/native-dispatch-v2"))
    parser.add_argument("--evidence", required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--execute-native", action="store_true", help="Separate explicit root grant required for exactly one case")
    group.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    info = read(args.fixture_info)
    tokens = read(info["tokens"])
    headers = {"X-Console-User": "alice", "X-Console-Tenant": "default", "X-Console-Role": "ADMIN", "X-AI-User-Token": tokens["alice"]}
    if args.execute_native:
        frozen = read(Path(args.evidence) / "frozen-case.json")
        if frozen["case_id"] != args.case_id:
            raise ValueError("Case binding changed")
        return execute(args, info, headers, frozen)
    with httpx.Client(base_url=local(info["console"]), headers=headers, timeout=40, follow_redirects=False) as client:
        prepare(args, info, client)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
