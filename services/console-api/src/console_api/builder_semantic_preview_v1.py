"""Read-only semantic preview; source locations never become human intent.

Private inputs must be freshly read by the authenticated parent service. No
route, DB write, resource fetch, proposal action or save capability lives here.
"""

from copy import deepcopy

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_placement_v1 as placement
from console_api.builder_contracts import DraftPayload
from console_api.builder_planning_context import ModelProfile

PROTOCOL = "builder-semantic-resource-preview-v1"


class PreviewError(ValueError):
    code = "BUILDER_SEMANTIC_PREVIEW_CURRENT_SOURCE_INVALID"


def _require(condition):
    if not condition:
        raise PreviewError("Current source or resource differs; nothing proposed or saved")


def _same(a, b):
    return sources.canonical(a) == sources.canonical(b)


def _contains(config, template):
    return type(config) is dict and all(
        key in config and (_contains(config[key], value) if type(value) is dict else _same(config[key], value))
        for key, value in template.items()
    )


def build_preview(bundle, extraction_payload, *, current_context, baseline):
    """Rebind original claims and validate fresh local standalone profile.

    current_context is the full response from build_context, obtained by the
    parent for the current authenticated human, never accepted from the browser.
    Baseline is the current owned draft or None. This helper cannot establish
    freshness itself; parent must typed-CAS the same source before persisting.
    Missing template fields clarify rather than silently injecting defaults.
    """
    sources.source_catalog(bundle)
    scope = bundle["scope"]
    _require(type(current_context) is dict)
    _require(current_context.get("protocol") == "builder-planning-context-response-v1")
    for key in ("tenant_id", "user_id", "session_id", "agent_id", "version"):
        _require(_same(current_context.get(key), scope[key]))
    _require(current_context.get("complete") is False)
    _require(current_context.get("baseline_digest") == sources.digest(baseline))
    source_baseline = (
        {key: baseline[key] for key in ("system_prompt", "model_alias", "harness", "config")} if baseline is not None else None
    )
    _require(sources.digest(source_baseline) == scope["baseline_digest"])
    revision = baseline["revision"] if baseline is not None else 0
    _require(type(revision) is int and revision == scope["agent_revision"] == current_context.get("baseline_revision"))
    if baseline is not None:
        _require(baseline.get("status") == "draft")
    capabilities = current_context.get("capabilities")
    _require(type(capabilities) is dict and capabilities.get("protocol") in {"builder-planning-context-v1", "builder-planning-context-v2"})
    _require(capabilities.get("selection_is_authorization") is False and capabilities.get("complete") is False)
    _require(capabilities.get("context_digest") == sources.digest({k: v for k, v in capabilities.items() if k != "context_digest"}))
    models = capabilities.get("models")
    _require(type(models) is dict and models.get("status") == "verified_matches")
    profiles = models.get("items")
    _require(type(profiles) is list and len(profiles) == 1)
    profile = ModelProfile.model_validate(profiles[0]).model_dump(mode="json")
    base_config = baseline.get("config", {}) if baseline is not None else {}
    if extraction_payload.get("protocol") in {
        "builder-semantic-extract-v5",
        "builder-semantic-extract-v6",
        "builder-semantic-extract-v7",
        "builder-semantic-extract-v8",
        "builder-semantic-extract-v9",
    }:
        from console_api import builder_semantic_versions_v1

        bound = builder_semantic_versions_v1.get(extraction_payload["protocol"]).bind_untrusted_extraction(
            bundle,
            extraction_payload,
            baseline=source_baseline,
            **(
                {"context": current_context}
                if extraction_payload["protocol"]
                in {"builder-semantic-extract-v7", "builder-semantic-extract-v8", "builder-semantic-extract-v9"}
                else {}
            ),
        )
    elif extraction_payload.get("protocol") in {"builder-semantic-extract-v3", "builder-semantic-extract-v4"}:
        from console_api import builder_semantic_versions_v1 as versions

        bound = versions.get(extraction_payload["protocol"]).bind_untrusted_extraction(
            bundle, extraction_payload, baseline_config=base_config
        )
    else:
        bound = placement.bind_untrusted_extraction(bundle, extraction_payload, baseline_config=base_config)
    candidate = bound["candidate_preview"]
    reason = None
    if candidate is not None:
        _require(candidate["model_alias"] == profile["model_alias"] and candidate["harness"] == profile["harness"])
        DraftPayload.model_validate(candidate)
        if not all(key in candidate["config"] and _same(candidate["config"][key], value) for key, value in profile["config"].items()):
            reason = "explicit_execution_template_configuration_required"
        # Mirror the existing Runtime standalone profile_compatible contract:
        # presence of another execution/quality profile always conflicts, while
        # optional empty lists/maps remain exactly as originally supplied.
        forbidden = {
            "rag",
            "synthetic_rag",
            "retrieval_config",
            "knowledge",
            "retrieval",
            "draft_tools",
            "quality_tools",
            "draft_lifecycle",
            "quality_governed",
        }
        active_optional = {"skills", "resource_mounts", "hooks", "model_versions", "user_input", "discovery", "summaries"}
        if (
            forbidden.intersection(candidate["config"])
            or any(candidate["config"].get(key) for key in active_optional)
            or candidate["config"].get("data_class", "public") != "public"
            or candidate["config"].get("tools", []) != []
        ):
            reason = "selected_local_profile_incompatible_configuration"
        # All full existing values stay; a whole replacement cannot silently drop
        # unrelated baseline keys even when the extraction itself was literal.
        if extraction_payload.get("protocol") not in {
            "builder-semantic-extract-v5",
            "builder-semantic-extract-v6",
            "builder-semantic-extract-v7",
            "builder-semantic-extract-v8",
            "builder-semantic-extract-v9",
        } and not _contains(candidate["config"], base_config):
            reason = "existing_configuration_requires_explicit_change_confirmation"
    result = {
        "protocol": PROTOCOL,
        "scope": deepcopy(scope),
        "source_bundle": deepcopy(bundle),
        "raw_extraction": deepcopy(extraction_payload),
        "bound_extraction": bound,
        "current_context_digest": capabilities["context_digest"],
        "current_profile": deepcopy(profile),
        "candidate_preview": deepcopy(candidate),
        "resource_compatible": candidate is not None and reason is None,
        "clarification_reason": reason,
        "next_step": "clarify" if candidate is None or reason else "explicit_human_intent_confirmation",
        "semantic_truth_verified": False,
        "human_intent_confirmed": False,
        "saveable": False,
        "confirmable": False,
        "authorizes_actions": False,
        "postprocessing_repair": False,
    }
    return {**result, "preview_digest": sources.digest(result)}
