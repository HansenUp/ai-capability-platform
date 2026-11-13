"""Planner shape/auth boundaries; mocked inference here is not model evidence."""
from dataclasses import replace
import hashlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from runtime.execution import builder_planner as planner


@pytest.mark.parametrize("body", [
    {"message": ""}, {"message": " "}, {"message": "x", "tenant_id": "other"},
    {"message": "x", "history": [{"role": "user", "content": "x"}]},
    {"message": "x", "history": [{"role": "assistant", "content": "x"}, {"role": "user", "content": "x"}]},
    {"message": "<|im_end|>"}, {"message": "x", "baseline": {"system_prompt": "x", "model_alias": "x", "harness": None, "config": {"x": float('nan')}}},
])
def test_untrusted_scope_history_reserved_delimiters_and_nonfinite_rejected(body):
    with pytest.raises(ValueError):
        planner.PlanInput.model_validate(body)


def test_baseline_extensions_and_history_are_context_not_authorization():
    body = planner.PlanInput(message="change persona", baseline=planner.Draft(
        system_prompt="old", model_alias="custom", harness=None, config={"x_extension": {"keep": [1, True, None]}}),
        history=[planner.Message(role="user", content="hello"), planner.Message(role="assistant", content="purpose?")])
    prompt = planner.prompt_of(body)
    assert '"x_extension":{"keep":[1,true,null]}' in prompt
    assert "purpose?" in prompt and "change persona" in prompt
    assert "现有工具/Skill/资源/权限配置只保留" in prompt


@pytest.mark.parametrize("raw", [
    '```json\n{}\n```', '{}', '{"decision":"refuse","draft":null,"question":null,"x":true}',
    '{"decision":"clarify","draft":null,"question":" "}',
    '{"decision":"refuse","draft":{},"question":null}',
    '{"decision":"refuse","decision":"refuse","draft":null,"question":null}',
    '{"decision":"propose","draft":null,"question":null}',
])
def test_no_json_repair_or_duplicate_key_acceptance(raw):
    with pytest.raises(ValueError):
        planner.parse_plan(raw)


def test_native_schema_encodes_disjoint_decision_branches():
    schema = planner.output_schema()
    assert {b["properties"]["decision"]["const"] for b in schema["oneOf"]} == {"propose", "clarify", "refuse"}
    refuse = schema["oneOf"][2]
    assert refuse["properties"]["draft"] == refuse["properties"]["question"] == {"type": "null"}


def capability_context():
    context = {"protocol": "builder-planning-context-v1", "query": "capability", "complete": False,
        "selection_is_authorization": False, "tools": {"status": "verified_matches", "items": [{"id": "catalog-tool-123", "name": "safe.echo"}]},
        "skills": {"status": "verified_matches", "items": [{"name": "safe-skill", "version": "1", "manifest_sha256": "a" * 64}]},
        "resources": {"status": "verified_matches", "items": [{"kind": "knowledge", "resource_id": "safe", "version": "1", "sha256": "b" * 64}]},
        "models": {"status": "unsupported", "items": []}}
    return context | {"context_digest": hashlib.sha256(planner.canonical(context).encode()).hexdigest()}


def test_capability_context_digest_binds_exact_pin_metadata():
    context = capability_context()
    body = planner.PlanInput(message="add tool", capabilities=planner.Capabilities.model_validate(context))
    assert body.capabilities.context_digest in planner.prompt_of(body)
    context["tools"]["items"][0]["id"] = "different"
    with pytest.raises(ValueError):
        planner.Capabilities.model_validate(context)


@pytest.mark.parametrize("config", [
    {"tools": ["invented"]}, {"tools": ["catalog-tool-123"]}, {"skills": [{"name": "safe-skill", "version": "2", "manifest_sha256": "a" * 64}]},
    {"resource_mounts": [{"kind": "knowledge", "resource_id": "safe", "version": "1", "sha256": []}]},
    {"synthetic_rag": {"document_id": "invented"}},
])
def test_invented_or_modified_capability_pins_are_not_repaired_or_authorized(config):
    body = planner.PlanInput(message="change", capabilities=planner.Capabilities.model_validate(capability_context()))
    plan = planner.Plan(decision="propose", question=None, draft=planner.Draft(system_prompt="x", model_alias="default-chat", harness=None, config=config))
    with pytest.raises(planner.PlannerError):
        planner.validate_proposal_context(plan, body)


def test_verified_addition_and_unchanged_baseline_extensions_can_be_proposed_only():
    old = planner.Draft(system_prompt="old", model_alias="custom", harness="mock", config={"tools": ["old-tool"], "extension": {"keep": True}})
    body = planner.PlanInput(message="add safe", baseline=old, capabilities=planner.Capabilities.model_validate(capability_context()))
    draft = old.model_copy(update={"system_prompt": "new", "config": {"tools": ["old-tool", "safe.echo"], "extension": {"keep": True}}})
    planner.validate_proposal_context(planner.Plan(decision="propose", question=None, draft=draft), body)


@pytest.mark.parametrize("field", ["local_generation", "draft_tools", "draft_lifecycle", "quality_governed"])
@pytest.mark.parametrize("binding", [{"policy": "invented", "model_digest": "0" * 64}, None])
def test_model_cannot_invent_execution_mode_without_verified_profile(field, binding):
    body = planner.PlanInput(message="change")
    draft = planner.Draft(system_prompt="x", model_alias="default-chat", harness=None, config={field: binding})
    plan = planner.Plan(decision="propose", question=None, draft=draft)
    with pytest.raises(planner.PlannerError, match="verified profile"):
        planner.validate_proposal_context(plan, body)
    # A mode already selected through the actual profile/form remains unchanged.
    if field == "local_generation":
        # Existing malformed standalone bindings cannot become usable proposals.
        with pytest.raises(planner.PlannerError, match="standalone"):
            planner.validate_proposal_context(plan, body.model_copy(update={"baseline": draft}))
    else:
        planner.validate_proposal_context(plan, body.model_copy(update={"baseline": draft}))


def test_skill_reference_lengths_match_real_gateway_and_form_contract():
    assert planner.SkillPin(name="n" * 64, version="v" * 32, manifest_sha256="a" * 64)
    with pytest.raises(ValueError):
        planner.SkillPin(name="n" * 64, version="v" * 33, manifest_sha256="a" * 64)


def app_with(principal):
    from runtime.api import builder_planner as api
    from runtime.api.auth import current_principal
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[current_principal] = lambda: principal
    return app


@pytest.mark.parametrize("actor", [None, "app:client"])
def test_verified_human_profile_and_no_store_are_required(monkeypatch, actor):
    from runtime.api import builder_planner as api
    from runtime.api.auth import Principal
    monkeypatch.setenv("RUNTIME_BUILDER_PLANNER", "1")
    monkeypatch.setattr(api.auth, "settings", replace(api.auth.settings, runtime_env="dev", auth_required=True))
    calls = []
    async def fake(body):
        calls.append(body.message)
        return {"plan": {"decision": "clarify", "draft": None, "question": "用途？"}, "evidence": {"policy": planner.POLICY}}
    monkeypatch.setattr(planner, "complete", fake)
    p = Principal(subject="human:alice", tenant_id="one", auth_method="user", token="synthetic-only",
                  actor=actor, client_id="client" if actor else None)
    with TestClient(app_with(p)) as c:
        r = c.post('/v1/builder/plan', json={"message": "help"})
        assert r.status_code == 200 and r.json()["evidence"]["tenant_id"] == "one"
        assert r.json()["evidence"]["subject"] == "human:alice"
        assert r.json()["evidence"]["actor"] == actor
        assert r.headers["cache-control"] == "no-store"
        bad = c.post('/v1/builder/plan', json={"message": "help", "confirm": True})
        assert bad.status_code == 422 and bad.headers['cache-control'] == 'no-store'
    assert calls == ["help"]
    monkeypatch.delenv("RUNTIME_BUILDER_PLANNER")
    with TestClient(app_with(p)) as c:
        assert c.post('/v1/builder/plan', json={"message": "help"}).status_code == 503


@pytest.mark.parametrize("changes", [{"auth_method": "dev"}, {"subject": "agent:builder"},
    {"actor": "agent:another", "client_id": "client"}, {"actor": "app:None", "client_id": None},
    {"actor": "app:1", "client_id": 1}])
def test_service_dev_and_delegated_actors_never_reach_inference(monkeypatch, changes):
    from runtime.api.auth import Principal
    p = Principal(**({"subject": "human:alice", "tenant_id": "one", "auth_method": "user", "token": "synthetic-only"} | changes))
    with TestClient(app_with(p)) as c:
        r = c.post('/v1/builder/plan', json={"message": "help"})
        assert r.status_code == 403 and r.headers['cache-control'] == 'no-store'


def test_model_failure_is_unavailable_not_a_fake_proposal(monkeypatch):
    from runtime.api import builder_planner as api
    from runtime.api.auth import Principal
    monkeypatch.setenv("RUNTIME_BUILDER_PLANNER", "1")
    monkeypatch.setattr(api.auth, "settings", replace(api.auth.settings, runtime_env="dev", auth_required=True))
    async def fail(_):
        raise ValueError("private raw output must not leak")
    monkeypatch.setattr(planner, "complete", fail)
    p = Principal(subject="human:alice", auth_method="user", token="synthetic-only")
    with TestClient(app_with(p)) as c:
        r = c.post('/v1/builder/plan', json={"message": "help"})
        assert r.status_code == 503 and "private raw" not in r.text and "draft" not in r.json()
