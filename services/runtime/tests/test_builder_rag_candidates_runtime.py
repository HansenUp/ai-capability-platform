"""No models/index creation: observed profiles and current ACL contracts."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from runtime.execution import builder_rag_candidates as candidates

DOC = {"document_id": "f5797e64-d8d8-453b-b27e-08e41584ba59", "version": "1", "sha256": "a" * 64,
       "filename": "public.txt"}


def profile():
    return {"profile_id": "local-synthetic-keyword-v1", "mode": "keyword", "document": dict(DOC),
            "model_alias": "default-chat", "harness": "mock", "config": {"data_class": "public", "tools": [],
            "synthetic_rag": {"document_id": DOC["document_id"], "version": "1", "sha256": "a" * 64, "top_k": 3}}}


def observed(value=None):
    value = value or profile()
    return [{"profile_ref": candidates.profile_ref(value), "profile": value}]


def baseline():
    return {"system_prompt": "keep", "model_alias": "default-chat", "harness": None,
            "config": {"tools": [], "opaque": {"constructor": "keep"}}}


def test_pure_assembly_preserves_unknown_extensions_and_is_not_authorization():
    original = baseline()
    before = deepcopy(original)
    items = observed()
    result = candidates.apply_observed_profile(original, items, items[0]["profile_ref"])
    assert original == before
    assert result["config"]["opaque"] == original["config"]["opaque"]
    assert result["config"]["synthetic_rag"] == profile()["config"]["synthetic_rag"]
    assert candidates.profile_ref(profile()) == candidates.profile_ref(dict(reversed(list(profile().items()))))


@pytest.mark.parametrize("key,value", [("tools", ["x"]), ("skills", [{"name": "x"}]),
    ("resource_mounts", [{"resource_id": "x"}]), ("local_generation", {}), ("synthetic_rag", {"x": "other"}),
    ("data_class", "private"), ("data_class", "internal"), ("draft_tools", {}), ("model_versions", {"x": 1})])
def test_no_silent_cleanup_downgrade_or_conflicting_pipeline(key, value):
    original = baseline()
    original["config"][key] = value
    before = deepcopy(original)
    items = observed()
    with pytest.raises(ValueError):
        candidates.apply_observed_profile(original, items, items[0]["profile_ref"])
    assert original == before


def test_observed_ref_is_exact_and_unique_and_source_pins_are_bound():
    items = observed()
    with pytest.raises(ValueError):
        candidates.apply_observed_profile(baseline(), items, "f" * 64)
    with pytest.raises(ValueError):
        candidates.apply_observed_profile(baseline(), items * 2, items[0]["profile_ref"])
    items[0]["profile"]["config"]["data_class"] = "internal"
    with pytest.raises(ValueError):
        candidates.apply_observed_profile(baseline(), items, items[0]["profile_ref"])
    value = profile()
    value["document"]["sha256"] = "b" * 64
    items = observed(value)
    with pytest.raises(ValueError):
        candidates.apply_observed_profile(baseline(), items, items[0]["profile_ref"])


@pytest.mark.asyncio
async def test_candidates_missing_neural_is_explicit_not_fallback_and_acl_rechecked(monkeypatch):
    calls = []
    monkeypatch.setattr(candidates.factory, "human", lambda p: None)
    async def catalog(*args):
        return {"items": [dict(DOC)]}
    async def create(session, principal, docid, version, sha, mode):
        calls.append(mode)
        if mode == "neural_generation":
            raise HTTPException(503, "private upstream message")
        return {"profile": profile()}
    monkeypatch.setattr(candidates.factory, "catalog", catalog)
    monkeypatch.setattr(candidates.factory, "create", create)
    result = await candidates.collect(None, SimpleNamespace())
    assert calls == ["keyword", "neural_generation", "keyword"]
    assert len(result["items"]) == 1 and result["items"][0]["profile"]["mode"] == "keyword"
    assert result["unavailable"] == [{"mode": "neural_generation", "code": "RAG_TEMPLATE_UNAVAILABLE"}]
    assert result["complete"] is False and result["selection_is_authorization"] is False


@pytest.mark.asyncio
async def test_final_acl_revocation_discards_previously_observed_profile(monkeypatch):
    monkeypatch.setattr(candidates.factory, "human", lambda p: None)
    async def catalog(*args):
        return {"items": [dict(DOC)]}
    calls = []
    async def create(*args):
        calls.append(args[-1])
        if len(calls) == 3:
            raise HTTPException(404, "revoked")
        if args[-1] == "neural_generation":
            raise HTTPException(503, "unavailable")
        return {"profile": profile()}
    monkeypatch.setattr(candidates.factory, "catalog", catalog)
    monkeypatch.setattr(candidates.factory, "create", create)
    with pytest.raises(HTTPException) as exc:
        await candidates.collect(None, SimpleNamespace())
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_empty_catalog_has_explicit_unavailability_without_model_work(monkeypatch):
    monkeypatch.setattr(candidates.factory, "human", lambda p: None)
    async def catalog(*args):
        return {"items": []}
    async def forbidden(*args):
        raise AssertionError("must not verify absent document")
    monkeypatch.setattr(candidates.factory, "catalog", catalog)
    monkeypatch.setattr(candidates.factory, "create", forbidden)
    result = await candidates.collect(None, SimpleNamespace())
    assert result["document"] is None and result["items"] == []
    assert len(result["unavailable"]) == 2
    assert {item["code"] for item in result["unavailable"]} == {"RAG_DOCUMENT_UNAVAILABLE"}


@pytest.mark.asyncio
async def test_timeout_has_fixed_code_and_never_returns_partial_success(monkeypatch):
    monkeypatch.setattr(candidates.factory, "human", lambda p: None)
    async def expired(*args):
        raise TimeoutError("private upstream text")
    monkeypatch.setattr(candidates, "_collect", expired)
    with pytest.raises(HTTPException) as exc:
        await candidates.collect(None, SimpleNamespace())
    assert exc.value.status_code == 503
    assert exc.value.detail == {"code": "RAG_CANDIDATES_TIMEOUT"}
