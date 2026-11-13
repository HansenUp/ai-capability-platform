"""Independent general resource-source contract checks; no blind case or inference."""

import json
from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v6 as v6
from ai_contract import builder_semantic_extract_v7 as subject


def case(update=False):
    baseline = (
        {
            "system_prompt": "Previous engineering persona.",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {"tools": [], "x_review": {"flag": False, "nil": None, "items": [1, "sample"]}},
        }
        if update
        else None
    )
    message = (
        "Set persona to Catalog engineering persona. Choose the current executable text profile. "
        "Present compatible setup separately. Keep other fields."
    )
    scope = {
        "tenant_id": "engineering",
        "user_id": "reviewer",
        "session_id": "owned-resource-review",
        "agent_id": "owned-target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 2 if update else 0,
        "baseline_digest": sources.digest(baseline),
    }
    row = {
        "turn_id": "human-current",
        "request_id": "public-engineering-source",
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "state": "planning",
        "message": message,
        "turn_input_digest": sources.digest(message),
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [row], current_turn_id=row["turn_id"], pending_action_id=None)
    profile = {
        "profile_id": "local-standalone-generation-v1",
        "model_alias": "local-qwen",
        "harness": "mock",
        "config": {"data_class": "public", "tools": [], "local_generation": {"policy": "locked-local-chat-v1", "model_digest": "a" * 64}},
        "model_id": "public-engineering-model",
        "revision": "b" * 40,
        "manifest_digest": "a" * 64,
    }
    capabilities = {
        "protocol": "builder-planning-context-v1",
        "complete": False,
        "selection_is_authorization": False,
        "models": {"status": "verified_matches", "items": [profile]},
    }
    capabilities["context_digest"] = sources.digest(capabilities)
    full = {"agent_id": scope["agent_id"], "version": scope["version"], "revision": 2, "status": "draft", **baseline} if baseline else None
    context = {
        "protocol": "builder-planning-context-response-v1",
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version")},
        "baseline_revision": scope["agent_revision"],
        "baseline_digest": sources.digest(full),
        "capabilities": capabilities,
        "complete": False,
    }
    human_ref = sources.source_catalog(bundle)["items"][0]["source_ref"]
    refs = v6.baseline_refs(bundle, baseline)
    fields = []
    for field in ("model_alias", "system_prompt", "config", "harness"):
        mode = "set" if field == "system_prompt" else "keep" if update else "template_pending" if field == "config" else "select_resource"
        quote = (
            "Catalog engineering persona."
            if field == "system_prompt"
            else "Keep other fields."
            if update
            else "Present compatible setup separately."
            if field == "config"
            else "Choose the current executable text profile."
        )
        fields.append(
            {
                "field": field,
                "mode": mode,
                "source": {"ref": human_ref, "quote": quote, "pointer": None},
                "supersedes": refs.get(field),
                "role_scope": "configuration_value",
                "resource_ref": sources.digest(profile) if mode in {"select_resource", "template_pending"} else None,
            }
        )
    wire = {
        "protocol": subject.PROTOCOL,
        "operation": "update" if update else "create",
        "decision": "extract",
        "question": None,
        "clarification_reason": None,
        "fields": fields,
    }
    return bundle, baseline, context, wire


def bind(bundle, baseline, context, wire):
    return subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)


def rehash(context):
    cap = context["capabilities"]
    cap["context_digest"] = sources.digest({k: v for k, v in cap.items() if k != "context_digest"})


def test_human_intent_catalog_values_and_pending_template_remain_separate():
    bundle, baseline, context, wire = case()
    old = deepcopy((bundle, context, wire))
    result = bind(bundle, baseline, context, wire)
    assert (bundle, context, wire) == old
    assert result["original_wire"] == wire and result["value_origins_separate"] is True
    assert result["candidate_preview"] == {
        "system_prompt": "Catalog engineering persona.",
        "model_alias": "local-qwen",
        "harness": "mock",
        "config": {},
    }
    records = result["revision_evidence"]
    assert [r["field"] for r in records] == [item["field"] for item in wire["fields"]]
    assert next(r for r in records if r["field"] == "model_alias")["value_origin"] == "current_catalog_selection"
    assert next(r for r in records if r["field"] == "config")["value_origin"] == "pending_explicit_template_application"
    assert all(r["authorizes_actions"] is r["semantic_truth_verified"] is False for r in records)
    assert result["saveable"] is result["confirmable"] is result["authorizes_actions"] is False
    assert "derived_v5_wire" not in result and "Private literal validation only" not in json.dumps(result)


def test_update_explicit_keep_does_not_erase_extensions_or_apply_new_template():
    bundle, baseline, context, wire = case(True)
    result = bind(bundle, baseline, context, wire)
    assert result["candidate_preview"]["config"] == baseline["config"]
    assert result["candidate_preview"]["harness"] == baseline["harness"]
    for r in result["revision_evidence"]:
        assert r["supersedes"] == v6.baseline_refs(bundle, baseline)[r["field"]]


def test_native_role_scope_is_public_legal_enum_not_internal_role_names():
    props = subject.native_function()["parameters"]["properties"]["fields"]["items"]["properties"]
    assert set(props["role_scope"]["enum"]) == {"configuration_value", "example_data", "unresolved"}
    assert set(props["mode"]["enum"]) == {"set", "keep", "select_resource", "template_pending"}
    assert props["resource_ref"]["type"] == ["string", "null"]


@pytest.mark.parametrize(
    "mutation",
    [
        "tenant",
        "user",
        "session",
        "agent",
        "version",
        "revision",
        "bool_revision",
        "baseline_digest",
        "catalog_digest",
        "cap_protocol",
        "complete",
        "authorization",
        "zero_profiles",
        "two_profiles",
        "unverified",
        "profile_extra",
        "alias",
        "harness",
        "manifest",
        "model_revision",
        "tools",
        "policy",
        "data_class",
        "config_extra",
    ],
)
def test_scope_catalog_and_profile_mismatch_rejected_even_if_rehashed(mutation):
    bundle, baseline, context, wire = case()
    cap = context["capabilities"]
    profile = cap["models"]["items"][0]
    if mutation in {"tenant", "user", "session", "agent", "version"}:
        context[
            {"tenant": "tenant_id", "user": "user_id", "session": "session_id", "agent": "agent_id", "version": "version"}[mutation]
        ] = "different"
    elif mutation in {"revision", "bool_revision"}:
        context["baseline_revision"] = True if mutation == "bool_revision" else 3
    elif mutation == "baseline_digest":
        context["baseline_digest"] = "e" * 64
    elif mutation == "catalog_digest":
        cap["context_digest"] = "e" * 64
    elif mutation == "cap_protocol":
        cap["protocol"] = "untrusted"
    elif mutation == "complete":
        cap["complete"] = True
    elif mutation == "authorization":
        cap["selection_is_authorization"] = True
    elif mutation == "zero_profiles":
        cap["models"]["items"] = []
    elif mutation == "two_profiles":
        cap["models"]["items"].append(deepcopy(profile))
    elif mutation == "unverified":
        cap["models"]["status"] = "unavailable"
    elif mutation == "profile_extra":
        profile["admin_override"] = True
    elif mutation == "alias":
        profile["model_alias"] = "unselected-alias"
    elif mutation == "harness":
        profile["harness"] = "other"
    elif mutation == "manifest":
        profile["manifest_digest"] = "c" * 64
    elif mutation == "model_revision":
        profile["revision"] = "mutable"
    elif mutation == "tools":
        profile["config"]["tools"] = ["write-anything"]
    elif mutation == "policy":
        profile["config"]["local_generation"]["policy"] = "unlocked"
    elif mutation == "data_class":
        profile["config"]["data_class"] = "secret"
    else:
        profile["config"]["unexpected"] = True
    if mutation != "catalog_digest":
        rehash(context)
    with pytest.raises((binding.ExtractionError, sources.SourceError)):
        bind(bundle, baseline, context, wire)


@pytest.mark.parametrize(
    "mutation",
    [
        "resource",
        "human_ref",
        "quote",
        "pointer",
        "persona_resource",
        "literal_resource",
        "role",
        "missing",
        "duplicate",
        "implicit",
        "wrong_supersedes",
    ],
)
def test_untrusted_resource_choice_cannot_supply_missing_human_or_baseline_evidence(mutation):
    bundle, baseline, context, wire = case()
    selected = wire["fields"][0]
    if mutation == "resource":
        selected["resource_ref"] = "f" * 64
    elif mutation == "human_ref":
        selected["source"]["ref"] = "f" * 16
    elif mutation == "quote":
        selected["source"]["quote"] = "not original"
    elif mutation == "pointer":
        selected["source"]["pointer"] = ""
    elif mutation == "persona_resource":
        wire["fields"][1]["mode"] = "select_resource"
    elif mutation == "literal_resource":
        wire["fields"][1]["resource_ref"] = selected["resource_ref"]
    elif mutation == "role":
        selected["role_scope"] = "instruction"
    elif mutation == "missing":
        wire["fields"].pop()
    elif mutation == "duplicate":
        wire["fields"][1] = deepcopy(selected)
    elif mutation == "implicit":
        selected.pop("mode")
    else:
        selected["supersedes"] = "f" * 16
    with pytest.raises((binding.ExtractionError, sources.SourceError)):
        bind(bundle, baseline, context, wire)


def test_ambiguous_resource_intent_has_real_question_no_candidate():
    bundle, baseline, context, wire = case()
    wire["fields"][0]["role_scope"] = "unresolved"
    wire.update(decision="clarify", question="Which intended text resource should be selected?", clarification_reason="ambiguous_role")
    result = bind(bundle, baseline, context, wire)
    assert result["candidate_preview"] is None and result["question"] == wire["question"]
    assert result["semantic_truth_verified"] is result["authorizes_actions"] is False


def test_template_pending_on_update_is_rejected_without_discarding_config():
    bundle, baseline, context, wire = case(True)
    item = next(i for i in wire["fields"] if i["field"] == "config")
    item.update(mode="template_pending", resource_ref=sources.digest(context["capabilities"]["models"]["items"][0]))
    with pytest.raises(binding.ExtractionError):
        bind(bundle, baseline, context, wire)
