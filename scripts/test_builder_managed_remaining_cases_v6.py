"""Offline driver contracts; no fixture HTTP, native process, or business action."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

SPEC = importlib.util.spec_from_file_location("remaining_driver", Path(__file__).with_name("verify_builder_managed_remaining_cases_v6.py"))
d = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(d)


def rag(filename="venue.txt"):
    profile = {
        "mode": "neural_generation",
        "document": {"filename": filename, "document_id": "doc"},
        "model_alias": "default-chat",
        "harness": "mock",
        "config": {"data_class": "public", "tools": [], "synthetic_rag": {"document_id": "doc", "sha256": "a" * 64}},
    }
    return {"profile": profile, "profile_ref": d.sha(profile)}


def test_original_independent_labels_are_frozen():
    inputs, labels = d.load_cases()
    assert len(inputs["case_messages"]) == 7
    assert labels["labels"]["C-ML-07"]["expected_decision"] == "cancelled_after_accepted_cancel"


def test_exact_neural_selection_and_full_config_expectation():
    item = rag()
    catalog = {"complete": False, "selection_is_authorization": False, "items": [item]}
    selected = d.select_rag(catalog, "venue.txt")
    label = {
        "expected_four_fields": {
            "system_prompt": "literal",
            "model_alias": "default-chat",
            "harness": "mock",
            "config": {"construction": "source", "x_venue": {"keep": True}},
        }
    }
    result = d.expectation(label, selected)
    assert result["system_prompt"] == "literal"
    assert result["config"]["synthetic_rag"] == item["profile"]["config"]["synthetic_rag"]
    assert result["config"]["x_venue"] == {"keep": True}
    assert "construction" not in result["config"]
    result["config"]["synthetic_rag"]["document_id"] = "changed"
    assert item["profile"]["config"]["synthetic_rag"]["document_id"] == "doc"


@pytest.mark.parametrize("kind", ["latest", "wrong_digest", "duplicate", "grant", "complete", "keyword"])
def test_rag_selection_does_not_guess_or_accept_changed_pins(kind):
    item = rag("different.txt" if kind == "latest" else "venue.txt")
    catalog = {"complete": kind == "complete", "selection_is_authorization": kind == "grant", "items": [item]}
    if kind == "wrong_digest":
        item["profile_ref"] = "0" * 64
    if kind == "duplicate":
        catalog["items"].append(item)
    if kind == "keyword":
        item["profile"]["mode"] = "keyword"
    with pytest.raises(ValueError):
        d.select_rag(catalog, "venue.txt")


@pytest.mark.parametrize("change", [{"decision": "deny"}, {"risk_level": "write_low"}, {"name": "ticket.get"}])
def test_tool_expected_requires_actual_target_allowed_read(change):
    tool = {"name": "ticket.search", "risk_level": "read", "decision": "allow", **change}
    with pytest.raises(ValueError):
        d.select_tools({"catalog": {"tools": [tool]}})


def test_tool_expected_exact_label_not_derived_from_model():
    _, labels = d.load_cases()
    d.select_tools({"catalog": {"tools": [{"name": "ticket.search", "risk_level": "read", "decision": "allow"}]}})
    expected = d.expectation(labels["labels"]["C-ML-03"])
    assert expected["config"]["tools"] == ["ticket.search"]
    assert type(expected["config"]["x_query"]["reviewed"]) is bool
    assert expected["config"]["x_query"]["reviewed"] is False


@pytest.mark.parametrize("field,value", [("model_alias", "unexpected"), ("harness", "unexpected")])
def test_rag_template_cannot_replace_fixed_execution_oracle(field, value):
    _, labels = d.load_cases()
    selected = rag()
    selected["profile"][field] = value
    with pytest.raises(ValueError, match="independent label"):
        d.expectation(labels["labels"]["C-ML-02"], selected)


@pytest.mark.parametrize("mutation", ["checked_at_only", "risk", "decision", "config_digest"])
def test_catalog_reread_ignores_only_timestamp_not_authority(mutation):
    body = {
        "session_id": "s",
        "agent_id": "a",
        "version": "1",
        "tenant_id": "default",
        "user_id": "alice",
        "catalog": {
            "checked_at": "2026-11-08T00:00:00+00:00",
            "config_digest": "a" * 64,
            "tools": [{"name": "ticket.search", "risk_level": "read", "decision": "allow"}],
        },
    }
    current = json.loads(json.dumps(body))
    current["catalog"]["checked_at"] = "2026-11-08T00:01:00+00:00"
    if mutation == "risk":
        current["catalog"]["tools"][0]["risk_level"] = "write_low"
    if mutation == "decision":
        current["catalog"]["tools"][0]["decision"] = "deny"
    if mutation == "config_digest":
        current["catalog"]["config_digest"] = "b" * 64
    with httpx.Client(base_url="http://127.0.0.1:1", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=current))) as client:
        args = (client, {"session_id": "s", "agent_id": "a"}, {}, "", {"tools": {"status": 200, "body": body}})
        if mutation == "checked_at_only":
            times = d.refresh_catalogs(*args)
            assert times["tools"]["previous_checked_at"] != times["tools"]["current_checked_at"]
            assert times["tools"]["time_is_authorization"] is False
        else:
            with pytest.raises(ValueError, match="catalog changed"):
                d.refresh_catalogs(*args)


@pytest.mark.parametrize("mutation", ["none", "bound", "version", "digest"])
def test_v6_tool_guide_proof_is_required(mutation):
    guide = d.tool_guide_identity()
    plan = {"message": "original"}
    binding = {"agent_version": d.VERSION, "planning_policy": d.POLICY, "run_id": "run-original", "definition_digest": "d" * 64}
    evidence = {
        "run_id": "run-original",
        "definition_digest": "d" * 64,
        "tenant_id": "default",
        "subject": "human:alice",
        "planning_policy": d.POLICY,
        "fresh_inference": True,
        "native_schema_sampling": True,
        "postprocessing_repair": False,
        "executes_actions": False,
        "sampling_and_validation_bound": True,
        "sampling_adaptation_policy": d.ADAPTATION,
        "context_origin": "managed_run_tool_observations",
        "input_digest": d.sha(plan),
        "native_evidence_digests": ["f" * 64],
        "tool_catalog_version": guide["version"],
        "tool_catalog_digest": guide["digest"],
        "tool_catalog_bound": True,
        "execution_choice_version": d.execution_choice_contract()["version"],
        "execution_choice_contract_digest": d.execution_choice_contract()["digest"],
        "execution_choice_bound": True,
        "managed_native_calls": 1,
    }
    if mutation == "bound":
        evidence["tool_catalog_bound"] = False
    if mutation == "version":
        evidence["tool_catalog_version"] = "unregistered"
    if mutation == "digest":
        evidence["tool_catalog_digest"] = "e" * 64
    turn = {"input": {"managed_run": binding, "planner_input": plan}, "result": {"evidence": evidence}}
    process = {"managed_run": {"version": d.VERSION, "run_id": "run-original", "definition_digest": "d" * 64}}
    assert d.profile_proof(
        turn,
        process,
        {"message": "original", "expected_tool_guide": guide, "expected_execution_choice_contract": d.execution_choice_contract()},
    ) is (mutation == "none")


@pytest.mark.parametrize("owner_exists,alice_denied", [(True, True), (False, True), (True, False)])
def test_foreign_existence_and_actual_denial_are_both_required(tmp_path, monkeypatch, owner_exists, alice_denied):
    token_file = tmp_path / "tokens.json"
    d.write(token_file, {"alice": "synthetic-alice", "foreign": "synthetic-foreign"})
    source = {
        "tenant_id": "s12-foreign",
        "subject": "human:foreign",
        "document_id": "doc",
        "filename": "foreign.txt",
        "version": "1",
        "sha256": "a" * 64,
    }

    def respond(request):
        foreign = request.headers["Authorization"] == "Bearer synthetic-foreign"
        if request.url.path.endswith("/identity"):
            return httpx.Response(
                200, json={"tenant_id": "s12-foreign" if foreign else "default", "subject": "human:foreign" if foreign else "human:alice"}
            )
        if request.url.path.endswith("/access"):
            return httpx.Response(200 if owner_exists else 404, json={"document_id": "doc", "active": True})
        return httpx.Response(200 if foreign or not alice_denied else 404, json=source)

    original = httpx.Client
    monkeypatch.setattr(d.httpx, "Client", lambda **kw: original(**kw, transport=httpx.MockTransport(respond)))
    if owner_exists and alice_denied:
        proof = d.verify_foreign_source({"tokens": token_file, "runtime": "http://127.0.0.1:1"}, {"forbidden_source": source})
        assert proof["owner_metadata_exists"] is True and proof["alice_denied_status"] == 404
        assert "filename" not in proof and "document_id" not in proof
    else:
        with pytest.raises(ValueError):
            d.verify_foreign_source({"tokens": token_file, "runtime": "http://127.0.0.1:1"}, {"forbidden_source": source})


def test_marker_blocks_second_dispatch_even_different_evidence(tmp_path):
    args = SimpleNamespace(native_marker_dir=tmp_path / "global", evidence=tmp_path / "first", case_id="C-ML-02")
    Path(args.evidence).mkdir()
    frozen = {"request_id": "original"}
    d.marker(args, frozen)
    args.evidence = tmp_path / "second"
    Path(args.evidence).mkdir()
    with pytest.raises(FileExistsError):
        d.marker(args, {"request_id": "new"})


def test_process_scope_rejects_other_nonce():
    frozen = {"session_id": "s", "agent_id": "a", "request_id": "original"}
    body = {
        "protocol": "builder-managed-process-v1",
        "scope": {"session_id": "s", "agent_id": "a", "version": "1", "tenant_id": "default", "user_id": "alice", "request_id": "other"},
    }
    with pytest.raises(ValueError):
        d.process_scope(body, frozen)


@pytest.mark.parametrize("case_id", ["C-ML-07", "C-ML-03"])
def test_prepare_freezes_actual_target_catalog_before_native(tmp_path, monkeypatch, case_id):
    selected = rag()
    prelude = tmp_path / "prelude.json"
    fixture = tmp_path / "fixture.json"
    freeze = tmp_path / "freeze.json"
    d.write(
        prelude,
        {
            "fixture_url": "http://127.0.0.1:1",
            "runtime_url": "http://127.0.0.1:2",
            "trusted_profiles": {"rag": selected["profile"]},
            "case_expected": [{"case_id": case_id, "readiness": "fixture_prepared_not_model_qualified"}],
        },
    )
    d.write(fixture, {})
    d.write(freeze, {})
    args = SimpleNamespace(case_id=case_id, prelude=prelude, fixture_info=fixture, source_freeze=freeze, evidence=tmp_path / "out")
    monkeypatch.setattr(d, "source_hashes", lambda _: {})
    seen = []
    target = {}

    def respond(request):
        seen.append((request.method, request.url.path))
        if request.method == "POST":
            target.update(json.loads(request.content))
            return httpx.Response(201, json={"session": {"id": "a" * 32}})
        if request.url.path == "/builder/sessions/" + "a" * 32:
            return httpx.Response(
                200, json={"baseline": None, "session": {"id": "a" * 32, **target, "pending_action_id": None, "revision": 1}}
            )
        scope = {"session_id": "a" * 32, **target, "tenant_id": "default", "user_id": "alice"}
        if request.url.path.endswith("/rag-candidate-profiles"):
            assert request.url.params["query"] == "venue.txt"
            return httpx.Response(200, json={**scope, "complete": False, "selection_is_authorization": False, "items": [selected]})
        return httpx.Response(
            200, json={**scope, "catalog": {"tools": [{"name": "ticket.search", "risk_level": "read", "decision": "allow"}]}}
        )

    with httpx.Client(base_url="http://127.0.0.1:1", transport=httpx.MockTransport(respond)) as client:
        frozen = d.prepare(args, {"url": "http://127.0.0.1:1", "runtime": "http://127.0.0.1:2"}, client)
    assert [path for method, path in seen if method == "POST"] == ["/builder/sessions"]
    assert frozen["expected_agent_revision"] == 0 and frozen["prepared_session_revision"] == 1
    assert "<authorized_filename>" not in frozen["message"]
    if case_id == "C-ML-07":
        assert frozen["expected_four_fields"] is None
        assert frozen["expected_decision"] == "cancelled_after_accepted_cancel"
    else:
        assert frozen["expected_four_fields"]["config"]["tools"] == ["ticket.search"]
    assert not (Path(args.evidence) / "native-dispatch-marker.json").exists()
    d.validate_artifacts(args, frozen)
    archived = Path(args.evidence) / "frozen-driver.py"
    assert archived.read_bytes() == Path(d.__file__).read_bytes()
    archived.write_bytes(archived.read_bytes()[:-4096])
    with pytest.raises(ValueError, match="Archived full driver"):
        d.validate_artifacts(args, frozen)
    archived.write_bytes(Path(d.__file__).read_bytes())
    changed = Path(args.evidence) / "frozen-case.json"
    changed.write_text(changed.read_text() + " ")
    with pytest.raises(ValueError, match="integrity"):
        d.validate_artifacts(args, frozen)


def test_c07_finally_releases_real_barrier_even_thread_start_failure(tmp_path, monkeypatch):
    files = {}
    for name in ["fixture", "freeze", "prelude"]:
        path = tmp_path / name
        path.write_text("{}")
        files[name] = path
    args = SimpleNamespace(
        evidence=tmp_path,
        fixture_info=files["fixture"],
        source_freeze=files["freeze"],
        prelude=files["prelude"],
        case_id="C-ML-07",
        native_marker_dir=tmp_path / "markers",
    )
    frozen = {
        "source_sha256": {},
        "driver_sha256": d.file_sha(d.__file__),
        "fixture_info_sha256": d.file_sha(files["fixture"]),
        "source_freeze_sha256": d.file_sha(files["freeze"]),
        "prelude_sha256": d.file_sha(files["prelude"]),
        "input_sha256": d.file_sha(d.CASES / "blind-input-cases.json"),
        "label_sha256": d.file_sha(d.CASES / "groundtruth-c-only-root-b.json"),
        "message": "literal",
        "message_digest": d.sha("literal"),
        "expected_four_fields": None,
        "expected_four_fields_digest": d.sha(None),
        "expected_agent_revision": 0,
        "prepared_session_revision": 1,
        "session_id": "s",
        "agent_id": "a",
        "version": "1",
        "request_id": "r",
    }
    seen = []

    def respond(request):
        seen.append((request.method, request.url.path))
        if request.url.path.endswith("/release"):
            return httpx.Response(200, json={"released": True})
        if request.url.path.endswith("/conversation"):
            return httpx.Response(200, json={"turns": []})
        if request.method == "GET":
            return httpx.Response(
                200,
                json={"baseline": None, "session": {"id": "s", "agent_id": "a", "version": "1", "pending_action_id": None, "revision": 1}},
            )
        return httpx.Response(200, json={"registered": True, "native_model_stub": False})

    original = httpx.Client
    monkeypatch.setattr(d, "validate_artifacts", lambda *_: ({}, "", {}))
    monkeypatch.setattr(d.httpx, "Client", lambda **kw: original(**kw, transport=httpx.MockTransport(respond)))

    class FailedThread:
        def __init__(self, **kw):
            pass

        def start(self):
            raise RuntimeError("synthetic driver launch failure")

    monkeypatch.setattr(d.threading, "Thread", FailedThread)
    with pytest.raises(RuntimeError):
        d.execute(args, {"console": "http://127.0.0.1:1"}, {}, frozen)
    assert seen == [
        ("GET", "/builder/sessions/s"),
        ("GET", "/builder/sessions/s/conversation"),
        ("POST", d.BARRIER),
        ("POST", d.BARRIER + "/release"),
    ]
    assert json.loads((tmp_path / "barrier-finally-release.json").read_text())["body"]["released"] is True
    assert ("POST", "/builder/sessions/s/conversation") not in seen


def test_consumed_c02_cannot_prepare_or_execute():
    args = SimpleNamespace(case_id="C-ML-02")
    with pytest.raises(ValueError, match="consumed"):
        d.prepare(args, {}, None)
    with pytest.raises(ValueError, match="consumed"):
        d.execute(args, {}, {}, {})


@pytest.mark.parametrize("mutation", ["bound", "digest", "version", "budget", "count"])
def test_choice_proof_and_eight_native_bound_fail_closed(mutation):
    # The same strict function is used for all non-cancel terminal decisions.
    guide = d.tool_guide_identity()
    choice = d.execution_choice_contract()
    binding = {"agent_version": d.VERSION, "planning_policy": d.POLICY, "run_id": "r", "definition_digest": "d" * 64}
    plan = {"message": "m"}
    e = {
        "run_id": "r",
        "definition_digest": "d" * 64,
        "tenant_id": "default",
        "subject": "human:alice",
        "planning_policy": d.POLICY,
        "fresh_inference": True,
        "native_schema_sampling": True,
        "postprocessing_repair": False,
        "executes_actions": False,
        "sampling_and_validation_bound": True,
        "sampling_adaptation_policy": d.ADAPTATION,
        "tool_catalog_version": guide["version"],
        "tool_catalog_digest": guide["digest"],
        "tool_catalog_bound": True,
        "execution_choice_version": choice["version"],
        "execution_choice_contract_digest": choice["digest"],
        "execution_choice_bound": True,
        "managed_native_calls": 1,
        "native_evidence_digests": ["a" * 64],
        "context_origin": "managed_run_tool_observations",
        "input_digest": d.sha(plan),
    }
    if mutation == "bound":
        e["execution_choice_bound"] = False
    if mutation == "digest":
        e["execution_choice_contract_digest"] = "0" * 64
    if mutation == "version":
        e["execution_choice_version"] = "unknown"
    if mutation == "budget":
        e["managed_native_calls"] = 9
    if mutation == "count":
        e["managed_native_calls"] = 2
    assert not d.profile_proof(
        {"input": {"managed_run": binding, "planner_input": plan}, "result": {"evidence": e}},
        {"managed_run": {"version": d.VERSION, "run_id": "r", "definition_digest": "d" * 64}},
        {"message": "m", "expected_tool_guide": guide, "expected_execution_choice_contract": choice},
    )
