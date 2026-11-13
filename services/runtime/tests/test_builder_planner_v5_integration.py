"""Isolated v5 request transport and guard integration; no model inference."""
import hashlib
import json
from pathlib import Path

import pytest
from test_builder_rag_patch_v5 import context, profile

from runtime.execution import builder_failure
from runtime.execution import builder_patch as patcher
from runtime.execution import builder_planner as p
from runtime.execution import builder_rag_patch_v5 as v5


def body():
    caps = {"protocol": "builder-planning-context-v2", "query": "public.txt", **{key: {"status": "unsupported", "items": []}
            for key in ("tools", "skills", "resources", "models")}, "complete": False, "selection_is_authorization": False,
            "rag_profiles": context().model_dump(mode="json")}
    caps["context_digest"] = hashlib.sha256(p.canonical(caps).encode()).hexdigest()
    return p.PlanInput(message="use observed keyword RAG", capabilities=caps)


def raw(*ops):
    return json.dumps({"decision": "propose", "operations": list(ops), "question": None})


def select():
    return {"op": "apply_rag_profile", "profile_ref": context().items[0].profile_ref}


def test_all_python_modules_are_loaded_from_isolated_stage():
    root = Path(__file__).resolve().parents[3]
    for module in (p, patcher, builder_failure, v5):
        assert Path(module.__file__).resolve().is_relative_to(root)


def test_v5_can_choose_existing_model_without_rag_candidates():
    from test_builder_patch_profiles import model_context

    caps = model_context()
    caps["protocol"] = "builder-planning-context-v2"
    rag = {"protocol": "builder-rag-planning-context-v1", "status": "unsupported", "items": [],
           "complete": False, "selection_is_authorization": False}
    rag["context_digest"] = hashlib.sha256(p.canonical(rag).encode()).hexdigest()
    caps["rag_profiles"] = rag
    caps.pop("context_digest")
    caps["context_digest"] = hashlib.sha256(p.canonical(caps).encode()).hexdigest()
    request = p.PlanInput(message="choose model", capabilities=caps)
    plan, _ = p.resolve_patch(raw({"op": "apply_model_profile", "profile_id": "local-standalone-generation-v1"},
                                  {"op": "set", "path": ["system_prompt"], "value": "public"}), request)
    assert plan.draft.system_prompt == "public"
    assert plan.draft.model_alias == "local-qwen" and plan.draft.harness == "mock"
    assert plan.draft.config == caps["models"]["items"][0]["config"]


def test_explicit_v5_rag_proposal_full_draft_and_frozen_old_request():
    plan, patch = p.resolve_patch(raw(select(), {"op": "set", "path": ["system_prompt"], "value": "public"}), body())
    assert plan.draft.config["synthetic_rag"] == profile()["config"]["synthetic_rag"]
    assert patch["operations"][0] == select()
    assert p.PlanInput(message="old").model_dump(mode="json") == {
        "message": "old", "history": [], "baseline": None, "capabilities": None}


def test_v5_requires_explicit_nested_context_and_no_unknown_source_pin():
    with pytest.raises(ValueError):
        p.resolve_patch(raw(select()), p.PlanInput(message="old"))
    invalid = select()
    invalid["profile_ref"] = "f" * 64
    with pytest.raises(ValueError):
        p.resolve_patch(raw(invalid), body())
    with pytest.raises(ValueError):
        p.resolve_patch(raw({"op": "set", "path": ["config", "synthetic_rag"],
                             "value": profile()["config"]["synthetic_rag"]}), body())


def test_final_guard_still_rejects_unobserved_tools_and_sibling_execution_binding():
    for key, value in (("tools", ["invented"]), ("local_generation", {"policy": "madeup"}),
                       ("model_versions", {"x": "new"})):
        with pytest.raises(ValueError):
            p.resolve_patch(raw({"op": "set", "path": ["config", key], "value": value}), body())


def test_all_historical_policy_prompt_and_schema_hashes_unchanged():
    expected = {
        p.PATCH_POLICY_V1: ("6bbb4ad69db9da42185442670af44bb1a2339d0d56ffb1bd1ef0c2a85f53abd2", "56d0e9198e16f90ead7eaae47c202676a025842b2a90e2deb46b4b320c11c90c"),
        p.PATCH_POLICY_V2: ("117cfa4c125bbdb3816f099aa7aa909a7af5e9f56629cdfda41ea894c38b8fa2", "56d0e9198e16f90ead7eaae47c202676a025842b2a90e2deb46b4b320c11c90c"),
        p.PATCH_POLICY_V3: ("6f823fb9c38394a9d57463e4c0019c3cb3503a393f8537d502479199587b02d3", "aaa715f33da34465cdb69edeff714544714cf716d7658d750cc16eb5d9f808db"),
        p.PATCH_POLICY_V4: ("329ae99ea7271ecd9ca5a7fa968a3cb964ae783e06cb48dfd29df123c2e22d14", "921f773802291b4d433fe89ffb8212f482fbfc2c5896e84d8c38a55c9f561e6e")}
    for policy, hashes in expected.items():
        assert hashlib.sha256(p.system_prompt_for_policy(policy).encode()).hexdigest() == hashes[0]
        assert hashlib.sha256(p.sampling_schema_text(p.patch_schema(policy)).encode()).hexdigest() == hashes[1]
        with pytest.raises(ValueError):
            p.parse_patch(raw(select()), policy=policy)


def test_golden_legacy_canonical_and_v5_hmac_roundtrip(monkeypatch):
    from ai_contract import builder_context_transport
    from ai_contract.builder_context_transport import make_context_header, verify_context_header
    assert Path(builder_context_transport.__file__).resolve().is_relative_to(Path(__file__).resolve().parents[3])
    golden = '{"baseline":null,"capabilities":null,"history":[],"message":"old"}'
    assert p.canonical(p.PlanInput(message="old").model_dump(mode="json")) == golden
    caps = body().capabilities.model_dump(mode="json")
    del caps["rag_profiles"]
    caps["protocol"] = "builder-planning-context-v1"
    caps.pop("context_digest")
    caps["context_digest"] = hashlib.sha256(p.canonical(caps).encode()).hexdigest()
    old_body = {"message": "old", "history": [], "baseline": None, "capabilities": caps}
    assert p.PlanInput.model_validate(old_body).model_dump(mode="json") == old_body
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "42" * 32)
    current = body().model_dump(mode="json")
    proof = make_context_header(current, tenant="one", subject="human:alice", session_id="a" * 64)
    verified = verify_context_header(proof, current, tenant="one", subject="human:alice")
    assert verified["session_id"] == "a" * 64
    changed = p.PlanInput.model_validate(current).model_dump(mode="json")
    changed["capabilities"]["rag_profiles"]["status"] = "unavailable"
    with pytest.raises(ValueError):
        verify_context_header(proof, changed, tenant="one", subject="human:alice")


def test_generated_evidence_uses_actual_v5_assembly_without_native(monkeypatch):
    output = raw(select())
    monkeypatch.setattr(p, "infer", lambda *a, **kw: {"raw_output": output, "evidence": {"planning_policy": p.PATCH_POLICY}})
    result = p.generate(body())
    assert result["evidence"]["draft_assembly"] == "atomic-typed-patch-v5"
    assert result["evidence"]["model_operations"]["operations"] == [select()]
    assert result["plan"]["draft"]["config"]["synthetic_rag"] == profile()["config"]["synthetic_rag"]
