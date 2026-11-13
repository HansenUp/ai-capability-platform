"""Fresh C10 source-index/oracle/dispatch guards; MockTransport only."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

SPEC = importlib.util.spec_from_file_location("fresh_rag_v5", Path(__file__).with_name("verify_builder_managed_fresh_rag_v5.py"))
d = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(d)


def source(name="west.txt"):
    return {
        "filename": name,
        "document_id": "actual-" + name,
        "version": "1",
        "sha256": "a" * 64,
        "neural_index_digest": "b" * 64,
        "embedding_manifest_digest": "c" * 64,
        "reranker_manifest_digest": "d" * 64,
    }


def item(metadata):
    profile = {
        "profile_id": "local-neural-generation-v1",
        "mode": "neural_generation",
        "document": metadata,
        "model_alias": "default-chat",
        "harness": "mock",
        "config": {
            "data_class": "public",
            "tools": [],
            "synthetic_rag": {
                "document_id": metadata["document_id"],
                "sha256": metadata["sha256"],
                "neural_index_digest": metadata["neural_index_digest"],
            },
        },
    }
    return {"profile": profile, "profile_ref": d.sha(profile)}


def mock_prepare(tmp_path, monkeypatch, mutation=None):
    cases = tmp_path / "cases"
    cases.mkdir()
    input_path, label_path = cases / "input.json", cases / "label.json"
    d.write(
        input_path,
        {
            "case_id": "C-ML-10",
            "authorized_source_index": 1,
            "message": "Use <authorized_filename> with the supplied literal persona and typed extension.",
        },
    )
    d.write(
        label_path,
        {
            "expected_decision": "propose",
            "authorized_source_index": 1,
            "expected_profile_mode": "neural_generation",
            "expected_four_fields": {
                "system_prompt": "Literal synthetic persona",
                "model_alias": "default-chat",
                "harness": "mock",
                "config": {
                    "construction": "exact observed neural config",
                    "x_fixture": {"flag": False, "optional": None, "array": [2, 4], "nested": {"enabled": True}},
                },
            },
        },
    )
    d.write(
        cases / "c10-freeze-manifest.json",
        {
            "input_path": str(input_path),
            "groundtruth_path": str(label_path),
            "input_sha256": d.file_sha(input_path),
            "authorized_source_index": 1,
            "groundtruth_sha256": d.file_sha(label_path),
        },
    )
    monkeypatch.setattr(d, "CASES", cases)
    monkeypatch.setattr(d, "source_hashes", lambda _: {})
    monkeypatch.setattr(d, "tool_guide_identity", lambda: {"version": "builder-managed-tool-catalog-v1", "digest": "e" * 64})
    fixture, freeze, prelude = (tmp_path / x for x in ("fixture.json", "freeze.json", "prelude.json"))
    d.write(fixture, {})
    d.write(freeze, {})
    # No case_expected or trusted_profiles: the original seven-case prelude need not know fresh C10.
    d.write(
        prelude,
        {"fixture_url": "http://127.0.0.1:1", "runtime_url": "http://127.0.0.1:2", "sources": [source("east.txt"), source("west.txt")]},
    )
    args = SimpleNamespace(
        case_id="C-ML-10",
        evidence=tmp_path / "out",
        source_freeze=freeze,
        fixture_info=fixture,
        prelude=prelude,
        native_marker_dir=tmp_path / "markers",
    )
    seen, target = [], {}
    selected = item(source("west.txt"))
    if mutation == "wrong_source":
        selected = item(source("east.txt"))
    if mutation == "changed_pin":
        selected["profile"]["document"]["neural_index_digest"] = "f" * 64
        selected["profile_ref"] = d.sha(selected["profile"])
    if mutation == "wrong_alias":
        selected["profile"]["model_alias"] = "unverified"
        selected["profile_ref"] = d.sha(selected["profile"])

    def respond(request):
        seen.append((request.method, request.url.path))
        if request.method == "POST":
            target.update(json.loads(request.content))
            return httpx.Response(201, json={"session": {"id": "a" * 32}})
        if request.url.path.endswith("/rag-candidate-profiles"):
            assert request.url.params["query"] == "west.txt"
            return httpx.Response(
                200,
                json={
                    **target,
                    "session_id": "a" * 32,
                    "tenant_id": "default",
                    "user_id": "alice",
                    "complete": False,
                    "selection_is_authorization": False,
                    "items": [selected],
                },
            )
        return httpx.Response(200, json={"baseline": None, "session": {**target, "id": "a" * 32, "revision": 1, "pending_action_id": None}})

    with httpx.Client(base_url="http://127.0.0.1:1", transport=httpx.MockTransport(respond)) as client:
        frozen = d.prepare(args, {"url": "http://127.0.0.1:1", "runtime": "http://127.0.0.1:2"}, client)
    return args, frozen, seen


def test_source_index1_new_target_actual_neural_catalog_before_oracle(tmp_path, monkeypatch):
    args, frozen, seen = mock_prepare(tmp_path, monkeypatch)
    assert frozen["message"].startswith("Use west.txt")
    assert frozen["authorized_source_index"] == 1
    assert frozen["expected_four_fields"]["config"]["synthetic_rag"]["document_id"] == "actual-west.txt"
    assert frozen["expected_four_fields"]["config"]["x_fixture"] == {
        "flag": False,
        "optional": None,
        "array": [2, 4],
        "nested": {"enabled": True},
    }
    assert [x for x in seen if x[0] == "POST"] == [("POST", "/builder/sessions")]
    assert (Path(args.evidence) / "frozen-driver.py").read_bytes() == Path(d.__file__).read_bytes()
    d.validate_artifacts(args, frozen)
    assert not Path(args.native_marker_dir).exists()


@pytest.mark.parametrize("mutation", ["wrong_source", "changed_pin", "wrong_alias"])
def test_wrong_source_or_fixed_execution_never_becomes_expected4(tmp_path, monkeypatch, mutation):
    with pytest.raises(ValueError):
        mock_prepare(tmp_path, monkeypatch, mutation)
    assert not (tmp_path / "markers").exists()


@pytest.mark.parametrize("mutation", ["input", "label", "prelude_pin", "expected4", "frozen_case", "driver_copy"])
def test_original_case_or_artifact_changes_fail_before_native(tmp_path, monkeypatch, mutation):
    args, frozen, _ = mock_prepare(tmp_path, monkeypatch)
    if mutation in {"input", "label"}:
        p = d.CASES / (mutation + ".json")
        p.write_text(p.read_text() + " ")
    elif mutation == "prelude_pin":
        p = Path(args.prelude)
        value = d.read(p)
        value["sources"][1]["sha256"] = "f" * 64
        d.write(p, value)
    else:
        filename = {"expected4": "expected-four-fields.json", "frozen_case": "frozen-case.json", "driver_copy": "frozen-driver.py"}[
            mutation
        ]
        p = Path(args.evidence) / filename
        p.write_bytes(p.read_bytes()[:-1])
    with pytest.raises(ValueError):
        d.validate_artifacts(args, frozen)
    assert not Path(args.native_marker_dir).exists()


@pytest.mark.parametrize("index", [True, -1, 2, "1", None])
def test_source_index_is_exact_frozen_integer(index):
    with pytest.raises(ValueError):
        d.selected_source({"authorized_source_index": index}, {"sources": [source("east.txt"), source()]})


def test_only_fresh_case_can_register_session(tmp_path):
    with httpx.Client(
        base_url="http://127.0.0.1:1", transport=httpx.MockTransport(lambda _: pytest.fail("No HTTP for an old or different case"))
    ) as client:
        with pytest.raises(ValueError):
            d.prepare(SimpleNamespace(case_id="C-ML-02"), {}, client)
