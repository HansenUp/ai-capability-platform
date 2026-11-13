"""Fresh V3 driver guards only: all HTTP uses MockTransport, no native worker."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

SPEC = importlib.util.spec_from_file_location("fresh_case_v3", Path(__file__).with_name("verify_builder_managed_fresh_case_v3.py"))
d = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(d)


def catalog():
    return {
        "available": True,
        "selection_is_execution_permission": False,
        "metadata": {"manifest_digest": "a" * 64},
        "profiles": [
            {
                "profile_id": "local-standalone-generation-v1",
                "model_alias": "local-qwen",
                "harness": "mock",
                "config": {
                    "data_class": "public",
                    "tools": [],
                    "local_generation": {"policy": "locked-local-chat-v1", "model_digest": "a" * 64},
                },
            }
        ],
    }


def test_full4_preserves_literal_persona_and_opaque_types():
    label = {
        "expected_four_fields": {
            "system_prompt": "Literal persona",
            "config": {"construction": "actual profile plus extension", "x_custom": {"flag": False, "empty": None, "list": [2, 3]}},
        }
    }
    c = catalog()
    expected = d.expected_four("C-ML-09", label, c, {})
    assert expected["system_prompt"] == "Literal persona"
    assert expected["config"]["local_generation"]["model_digest"] == "a" * 64
    assert expected["config"]["x_custom"] == {"flag": False, "empty": None, "list": [2, 3]}
    expected["config"]["local_generation"]["model_digest"] = "b" * 64
    assert c["profiles"][0]["config"]["local_generation"]["model_digest"] == "a" * 64


@pytest.mark.parametrize("mutation", ["unavailable", "grant", "extra", "alias", "harness", "pin", "tools"])
def test_wrong_catalog_never_becomes_oracle(mutation):
    c = catalog()
    p = c["profiles"][0]
    if mutation == "unavailable":
        c["available"] = False
    elif mutation == "grant":
        c["selection_is_execution_permission"] = True
    elif mutation == "extra":
        p["unverified"] = True
    elif mutation in {"alias", "harness"}:
        p["model_alias" if mutation == "alias" else "harness"] = "wrong"
    elif mutation == "pin":
        p["config"]["local_generation"]["model_digest"] = "b" * 64
    else:
        p["config"]["tools"] = ["ticket.search"]
    with pytest.raises(ValueError):
        d.expected_four("C-ML-09", {"expected_four_fields": {"system_prompt": "literal", "config": {}}}, c, {})


def prepared(tmp_path, monkeypatch):
    cases = tmp_path / "cases"
    cases.mkdir()
    input_path, label_path = cases / "input.json", cases / "label.json"
    d.write(input_path, {"case_id": "C-ML-09", "message": "A synthetic literal request before inference."})
    d.write(
        label_path,
        {
            "expected_decision": "propose",
            "expected_four_fields": {
                "system_prompt": "Synthetic target persona",
                "config": {"construction": "profile plus opaque", "x_custom": False},
            },
        },
    )
    d.write(
        cases / "c09-freeze-manifest.json",
        {
            "input_path": str(input_path),
            "groundtruth_path": str(label_path),
            "input_sha256": d.file_hash(input_path),
            "groundtruth_sha256": d.file_hash(label_path),
        },
    )
    monkeypatch.setattr(d, "CASES", cases)
    monkeypatch.setattr(d, "source_manifest", lambda _: {})
    fixture, freeze = tmp_path / "fixture.json", tmp_path / "freeze.json"
    d.write(fixture, {})
    d.write(freeze, {})
    args = SimpleNamespace(
        evidence=tmp_path / "out",
        case_id="C-ML-09",
        source_freeze=freeze,
        fixture_info=fixture,
        prelude=None,
        native_marker_dir=tmp_path / "markers",
    )
    seen, target = [], {}

    def respond(request):
        seen.append((request.method, request.url.path))
        if request.method == "POST":
            target.update(json.loads(request.content))
            return httpx.Response(201, json={"session": {"id": "a" * 32}})
        if request.url.path.endswith("/conversation"):
            return httpx.Response(200, json={"turns": []})
        if request.url.path.endswith("/model-profiles"):
            return httpx.Response(200, json={**catalog(), **target, "session_id": "a" * 32, "tenant_id": "default", "user_id": "alice"})
        return httpx.Response(200, json={"baseline": None, "session": {**target, "id": "a" * 32, "pending_action_id": None, "revision": 1}})

    transport = httpx.MockTransport(respond)
    with httpx.Client(base_url="http://127.0.0.1:1", transport=transport) as client:
        frozen = d.prepare(args, {}, client)
    return args, frozen, transport, seen


def test_mock_prepare_and_current_oracle_validate_never_plan(tmp_path, monkeypatch):
    args, frozen, transport, seen = prepared(tmp_path, monkeypatch)
    with httpx.Client(base_url="http://127.0.0.1:1", transport=transport) as client:
        d.validate_prepared(args, frozen, client)
    assert [x for x in seen if x[0] == "POST"] == [("POST", "/builder/sessions")]
    assert frozen["expected_agent_revision"] == 0
    assert frozen["prepared_session_revision"] == 1
    assert frozen["planning_policy"] == "builder-managed-tool-decision-v11"
    assert frozen["managed_version"] == "managed-builder-v3"
    assert not Path(args.native_marker_dir).exists()


@pytest.mark.parametrize("mutation", ["frozen", "expected", "original", "label", "catalog", "history", "revision"])
def test_execute_precondition_rejects_changed_or_consumed_case(tmp_path, monkeypatch, mutation):
    args, frozen, transport, _ = prepared(tmp_path, monkeypatch)
    if mutation in {"frozen", "expected"}:
        path = Path(args.evidence) / ("frozen-case.json" if mutation == "frozen" else "expected-four-fields.json")
        path.write_text(path.read_text() + " ")
    if mutation == "original":
        d.write(d.CASES / "input.json", {"case_id": "C-ML-09", "message": "altered"})
    if mutation == "label":
        d.write(d.CASES / "label.json", {"expected_decision": "clarify", "expected_four_fields": None})
    if mutation in {"catalog", "history", "revision"}:
        old = transport

        def respond(request):
            response = old.handle_request(request)
            value = json.loads(response.content)
            if mutation == "catalog" and request.url.path.endswith("/model-profiles"):
                value["metadata"]["manifest_digest"] = "b" * 64
            if mutation == "history" and request.url.path.endswith("/conversation"):
                value["turns"] = [{"request_id": "already-consumed"}]
            if mutation == "revision" and "session" in value:
                value["session"]["revision"] = 2
            return httpx.Response(response.status_code, json=value)

        transport = httpx.MockTransport(respond)
    with httpx.Client(base_url="http://127.0.0.1:1", transport=transport) as client, pytest.raises(ValueError):
        d.validate_prepared(args, frozen, client)
    assert not Path(args.native_marker_dir).exists()
