"""Pure versioned discovery wrapper; not an HTTP route or authorization service.

Only the current server-owned ToolBroker callback may supply observations.
Nothing here discovers, rewrites, saves or executes a profile.
"""

import hashlib
from copy import deepcopy

from fastapi import HTTPException

from . import builder_rag_candidates as legacy

PROTOCOL = "managed-builder-rag-discovery-v2"
GENERATIONS = {"legacy", "structured_v2", "structured_v3", "structured_14b_v4"}
POLICY = "bounded-cited-chat-json-v2"
PROFILE_ID = "local-neural-generation-json-v2"
POLICY_V3 = "bounded-cited-chat-json-v3"
PROFILE_ID_V3 = "local-neural-generation-json-v3"
POLICY_V4 = "bounded-cited-chat-json-14b-v4"
PROFILE_ID_V4 = "local-neural-generation-14b-json-v4"
MODEL_V4 = "7431da2cfb5c92e288a2193b52e90cdd9443eb363b7aee8cf719bd6a2c9bd676"


def invalid():
    raise HTTPException(502, "Versioned RAG observation cannot be verified")


def profile(value, *, generation):
    if type(generation) is not str or generation not in GENERATIONS:
        invalid()
    if type(value) is not dict or set(value) != {"profile_id", "mode", "document", "model_alias", "harness", "config"}:
        invalid()
    document = legacy.metadata(value["document"])
    if generation == "legacy" or value["mode"] == "keyword":
        return legacy.project_profile(value, document)
    config = value["config"]
    if (
        value["mode"] != "neural_generation"
        or value["profile_id"]
        != {"structured_v2": PROFILE_ID, "structured_v3": PROFILE_ID_V3, "structured_14b_v4": PROFILE_ID_V4}[generation]
        or value["model_alias"] != "default-chat"
        or value["harness"] != "mock"
        or type(config) is not dict
        or set(config) != {"data_class", "tools", "synthetic_rag"}
        or config["data_class"] != "public"
        or config["tools"] != []
    ):
        invalid()
    ref = config["synthetic_rag"]
    if (
        type(ref) is not dict
        or set(ref) != {"document_id", "version", "sha256", "top_k", "search", "generation"}
        or any(ref[key] != document[key] for key in ("document_id", "version", "sha256"))
        or type(ref["top_k"]) is not int
        or ref["top_k"] != 3
    ):
        invalid()
    search, gen = ref["search"], ref["generation"]
    if (
        type(search) is not dict
        or set(search) != {"mode", "vector_index_digest", "rerank", "neural"}
        or search["mode"] != "hybrid"
        or search["rerank"] is not True
        or type(gen) is not dict
        or set(gen) != {"model_digest", "evaluation", "policy"}
        or gen["policy"] != {"structured_v2": POLICY, "structured_v3": POLICY_V3, "structured_14b_v4": POLICY_V4}[generation]
    ):
        invalid()
    neural, evaluation = search["neural"], gen["evaluation"]
    if (
        type(neural) is not dict
        or set(neural) != {"embedding_digest", "reranker_digest"}
        or type(evaluation) is not dict
        or set(evaluation) != {"model_digest", "policy_version"}
        or evaluation["policy_version"] != "cited-claims-nli-v1"
        or not all(
            legacy.sha(pin) for pin in [search["vector_index_digest"], *neural.values(), gen["model_digest"], evaluation["model_digest"]]
        )
        or document.get("neural_index_digest") != search["vector_index_digest"]
        or document.get("embedding_manifest_digest") != neural["embedding_digest"]
        or document.get("reranker_manifest_digest") != neural["reranker_digest"]
    ):
        invalid()
    if generation == "structured_14b_v4" and gen["model_digest"] != MODEL_V4:
        invalid()
    return value


def wrap_observation(context, *, generation):
    """Strict immutable wrapper; generation is the actual server request selector."""
    if type(generation) is not str or generation not in GENERATIONS or type(context) is not dict:
        invalid()
    if context.get("protocol") == "managed-builder-rag-selection-required-v1":
        if (
            set(context) != {"protocol", "status", "items", "complete", "selection_is_authorization", "reason_code"}
            or context["status"] != "selection_required"
            or type(context["items"]) is not list
            or context["items"]
            or context["complete"] is not False
            or context["selection_is_authorization"] is not False
            or context["reason_code"] != "BUILDER_RAG_DOCUMENT_AMBIGUOUS"
        ):
            invalid()
    else:
        if (
            set(context) != {"protocol", "status", "items", "complete", "selection_is_authorization", "context_digest"}
            or context["protocol"] != "builder-rag-planning-context-v1"
            or type(context["status"]) is not str
            or context["status"] not in {"verified_matches", "no_verified_matches", "unsupported", "unavailable"}
            or type(context["items"]) is not list
            or len(context["items"]) > 2
            or context["complete"] is not False
            or context["selection_is_authorization"] is not False
            or (context["status"] == "verified_matches") is not bool(context["items"])
        ):
            invalid()
        unsigned = {key: value for key, value in context.items() if key != "context_digest"}
        if context["context_digest"] != hashlib.sha256(legacy.canonical(unsigned).encode()).hexdigest():
            invalid()
        modes, refs, document = set(), set(), None
        for item in context["items"]:
            if type(item) is not dict or set(item) != {"profile_ref", "profile"}:
                invalid()
            actual = profile(item["profile"], generation=generation)
            digest = hashlib.sha256(legacy.canonical(actual).encode()).hexdigest()
            if item["profile_ref"] != digest or digest in refs or actual["mode"] in modes:
                invalid()
            if document is not None and actual["document"] != document:
                invalid()
            document = actual["document"]
            modes.add(actual["mode"])
            refs.add(digest)
    if len(legacy.canonical(context).encode()) > 6144:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
    return {"protocol": PROTOCOL, "generation": generation, "context": deepcopy(context)}
