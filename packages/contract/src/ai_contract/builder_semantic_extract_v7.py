"""Explicit current-resource selection, distinct from literal human values.

No fallback fills missing fields. A resource selection is an unverified model
claim about a human quote. Current signed catalog, human intent/template consent
and before-save authorization remain separate mandatory gates.
"""

import hashlib
import re
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v6 as previous

PROTOCOL = "builder-semantic-extract-v7"
FIELDS = previous.FIELDS
ROOT_KEYS = previous.ROOT_KEYS
ITEM_KEYS = {"field", "mode", "source", "supersedes", "role_scope", "resource_ref"}


def baseline_values(bundle, baseline):
    return previous.baseline_values(bundle, baseline)


def baseline_refs(bundle, baseline):
    return previous.baseline_refs(bundle, baseline)


def resource_catalog(bundle, context):
    sources.source_catalog(bundle)
    binding._require(
        type(context) is dict and context.get("protocol") == "builder-planning-context-response-v1", "Current server context required"
    )
    for key in ("tenant_id", "user_id", "session_id", "agent_id", "version"):
        binding._require(context.get(key) == bundle["scope"][key], "Current resource scope differs")
    full_baseline_digest = context.get("baseline_digest")
    # Context binds the complete private draft; bundle binds its full4 projection.
    binding._require(
        type(full_baseline_digest) is str
        and re.fullmatch(r"[a-f0-9]{64}", full_baseline_digest)
        and type(context.get("baseline_revision")) is int
        and context["baseline_revision"] == bundle["scope"]["agent_revision"],
        "Current baseline revision differs",
    )
    if bundle["scope"]["agent_revision"] == 0:
        binding._require(full_baseline_digest == sources.digest(None), "New target baseline differs")
    cap = context.get("capabilities")
    binding._require(
        type(cap) is dict
        and cap.get("selection_is_authorization") is False
        and cap.get("protocol") in {"builder-planning-context-v1", "builder-planning-context-v2"}
        and cap.get("complete") is False
        and context.get("complete") is False,
        "Bounded current resource observation required",
    )
    binding._require(
        cap.get("context_digest") == sources.digest({k: v for k, v in cap.items() if k != "context_digest"}),
        "Current catalog digest differs",
    )
    models = cap.get("models")
    binding._require(
        type(models) is dict
        and models.get("status") == "verified_matches"
        and type(models.get("items")) is list
        and len(models["items"]) == 1,
        "Exactly one verified current local profile required",
    )
    profile = models["items"][0]
    binding._require(
        type(profile) is dict
        and profile.get("profile_id") == "local-standalone-generation-v1"
        and profile.get("model_alias") == "local-qwen"
        and profile.get("harness") == "mock"
        and type(profile.get("config")) is dict,
        "Supported local text profile required",
    )
    binding._require(
        set(profile) == {"profile_id", "model_alias", "harness", "config", "model_id", "revision", "manifest_digest"}
        and type(profile["model_id"]) is str
        and 0 < len(profile["model_id"]) <= 256
        and type(profile["revision"]) is str
        and re.fullmatch(r"[a-f0-9]{40}", profile["revision"])
        and type(profile["manifest_digest"]) is str
        and re.fullmatch(r"[a-f0-9]{64}", profile["manifest_digest"]),
        "Complete locked local profile required",
    )
    config = profile["config"]
    binding._require(
        set(config) == {"data_class", "tools", "local_generation"}
        and config["data_class"] == "public"
        and config["tools"] == []
        and type(config["tools"]) is list
        and type(config["local_generation"]) is dict
        and config["local_generation"] == {"policy": "locked-local-chat-v1", "model_digest": profile["manifest_digest"]},
        "Locked local profile configuration differs",
    )
    return {
        "ref": sources.digest(profile),
        "profile": deepcopy(profile),
        "context_digest": cap["context_digest"],
        "selection_is_authorization": False,
    }


def planning_source(bundle, *, baseline=None, context=None):
    return {
        **previous.planning_source(bundle, baseline=baseline),
        "protocol": PROTOCOL,
        "current_resource": resource_catalog(bundle, context),
    }


def native_function():
    value = previous.native_function()
    value["name"] = "record_semantic_extraction_v7"
    props = value["parameters"]["properties"]
    props["protocol"]["enum"] = [PROTOCOL]
    item = props["fields"]["items"]
    item["required"] = sorted(ITEM_KEYS)
    item["properties"]["mode"]["enum"] += ["select_resource", "template_pending"]
    item["properties"]["resource_ref"] = {
        "type": ["string", "null"],
        "description": "Exact current_resource.ref for selection/template; null for literal/keep",
    }
    return value


def extraction_instructions():
    return (
        "Use record_semantic_extraction_v7 exactly once. Read full human history and current_resource. "
        "Every field occurs once for extract. operation=create/update exactly as supplied; role_scope remains unverified. "
        "Every source has exact eligible human ref, UNIQUE original quote, pointer. "
        "mode=set selects literal value (config COMPLETE JSON with pointer empty); mode=keep selects explicit human retention intent "
        "and keeps bound baseline. Both require resource_ref=null. No omission implies keep. "
        "For model_alias or harness, mode=select_resource may select the exact current_resource.ref based on the human request "
        "to choose/use that current local text resource; source.quote is the human SELECTION INTENT, pointer=null. "
        "The value then comes from catalog, never from a fabricated human alias. Do not demand internal aliases from ordinary users. "
        "For NEW target config only, mode=template_pending selects that same ref with the human request for a compatible template; "
        "source.quote is the human template/compatible configuration intent, pointer=null. This leaves raw config empty, "
        "not ready to save: full server template additions must be displayed and separately accepted by the human. "
        "Never use template_pending on update or to discard existing config. On update supersedes is exact baseline_field_ref, "
        "on create null. system_prompt always literal set or explicit baseline keep. Never derive persona from catalog. "
        "Missing intent, conflicting constraints, unsupported resources or ambiguity require decision=clarify, actual question, "
        "clarification_reason=missing_field/ambiguous_role/conflicting_sources. Extract question/reason=null. "
        "Do not invent resource_refs, user text, values, permissions, JSON, confirmation or approval. "
        "No save/run/publish authority; raw model arguments are preserved without repair."
    )


def bind_untrusted_extraction(bundle, extraction, *, baseline=None, baseline_config=None, context=None):
    catalog = resource_catalog(bundle, context)
    binding._require(
        type(extraction) is dict and set(extraction) == ROOT_KEYS and extraction.get("protocol") == PROTOCOL,
        "Explicit v7 envelope required",
    )
    fields = extraction["fields"]
    binding._require(type(fields) is list and len(fields) <= 4, "Bounded explicit fields required")
    literal, selected, seen = [], [], set()
    humans = {row["source_ref"]: row for row in sources.source_catalog(bundle)["items"]}
    refs = previous.baseline_refs(bundle, baseline)
    for item in fields:
        binding._require(type(item) is dict and set(item) == ITEM_KEYS, "Explicit v7 field evidence required")
        field, mode = item["field"], item["mode"]
        binding._require(type(field) is str and field in FIELDS and field not in seen, "Duplicate/unsupported field")
        seen.add(field)
        if mode in {"set", "keep"}:
            binding._require(item["resource_ref"] is None, "Literal/keep cannot claim catalog origin")
            literal.append({k: deepcopy(v) for k, v in item.items() if k != "resource_ref"})
            continue
        binding._require(
            (mode == "select_resource" and field in {"model_alias", "harness"})
            or (mode == "template_pending" and field == "config" and baseline is None),
            "Unsupported resource-derived field",
        )
        binding._require(
            item["resource_ref"] == catalog["ref"]
            and item["supersedes"] == refs.get(field)
            and item["role_scope"] in {"configuration_value", "example_data", "unresolved"},
            "Current resource/explicit change differs",
        )
        loc = item["source"]
        binding._require(
            type(loc) is dict
            and set(loc) == previous.SOURCE_KEYS
            and type(loc["ref"]) is str
            and loc["ref"] in humans
            and loc["pointer"] is None,
            "Eligible human selection intent required",
        )
        quote = loc["quote"]
        binding._require(type(quote) is str and bool(quote.strip()), "Original selection intent required")
        row = humans[loc["ref"]]
        start = row["message"].find(quote)
        binding._require(start >= 0 and row["message"].find(quote, start + 1) == -1, "Unique human selection quote required")
        value = {} if mode == "template_pending" else deepcopy(catalog["profile"][field])
        record = {
            "field": field,
            "path": [field],
            "change_kind": mode,
            "baseline_digest": bundle["scope"]["baseline_digest"],
            "supersedes": item["supersedes"],
            "turn_id": row["turn_id"],
            "turn_input_digest": row["turn_input_digest"],
            "source_ref": loc["ref"],
            "source_span": {"start": start, "end": start + len(quote)},
            "original_quote": quote,
            "pointer": None,
            "derived_typed_value": value,
            "value_origin": "pending_explicit_template_application" if mode == "template_pending" else "current_catalog_selection",
            "resource_ref": catalog["ref"],
            "current_context_digest": catalog["context_digest"],
            "model_claimed_scope": item["role_scope"],
            "semantic_truth_verified": False,
            "authorizes_actions": False,
        }
        selected.append({**record, "record_digest": sources.digest(record)})
    # The unchanged v6 binder validates literal/keep records. This private partial
    # validation is not a rewritten model result and is never exposed as one.
    partial = {
        **deepcopy(extraction),
        "protocol": previous.PROTOCOL,
        "fields": literal,
        "decision": "clarify",
        "question": "Private literal validation only",
        "clarification_reason": "conflicting_sources",
    }
    validated = previous.bind_untrusted_extraction(bundle, partial, baseline=baseline)
    validated.pop("derived_v5_wire", None)
    by_field = {r["field"]: r for r in validated["revision_evidence"] + selected}
    records = [by_field[item["field"]] for item in fields]
    decision, question, reason = (extraction[k] for k in ("decision", "question", "clarification_reason"))
    missing = sorted(set(FIELDS) - seen)
    if decision == "extract":
        binding._require(
            question is None and reason is None and not missing and all(r["model_claimed_scope"] == "configuration_value" for r in records),
            "Complete unambiguous explicit proposal required",
        )
    else:
        binding._require(
            decision == "clarify"
            and type(question) is str
            and 0 < len(question.strip()) <= 1000
            and reason in {"missing_field", "ambiguous_role", "conflicting_sources"},
            "Necessary clarification required",
        )
        binding._require(reason != "missing_field" or bool(missing), "Missing field evidence required")
        binding._require(
            reason != "ambiguous_role" or any(r["model_claimed_scope"] != "configuration_value" for r in records),
            "Ambiguity evidence required",
        )
    candidate = {r["field"]: deepcopy(r["derived_typed_value"]) for r in records}
    return {
        **validated,
        "protocol": PROTOCOL,
        "original_wire": deepcopy(extraction),
        "source_wire_digest": sources.digest(extraction),
        "candidate_preview": candidate if decision == "extract" else None,
        "revision_evidence": records,
        "missing_fields": missing,
        "decision": decision,
        "question": question,
        "clarification_reason": reason,
        "next_step": "clarify" if decision == "clarify" else "verify_resources_and_human_confirm",
        "value_origins_separate": True,
        "current_resource": catalog,
        "span_origin": "server_exact_unique_original_quote",
        "derived_spans_are_model_output": False,
    }


parse_model_arguments = binding.parse_model_arguments


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "prior_exact_quote_contract": previous.contract_digest(),
        }
    )
