"""Actual v2 evidence/quality dispatch, with native and NLI replaced only in tests."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from runtime.quality import reuse
from runtime.rag import generation, generation_policy, generation_v2, retrieval
from runtime.rag import quality as q

QUERY = "保修多久？"
PERSONA = "根据资料回答"
MODEL = "a" * 64
MANIFEST = {"manifest_digest": MODEL, "model_id": "unit-only"}


def retrieved(*, v2=True, matched=True):
    cfg = {
        "document_id": str(uuid4()),
        "version": "1",
        "sha256": "b" * 64,
        "search": {
            "mode": "hybrid",
            "rerank": True,
            "vector_index_digest": "c" * 64,
            "neural": {"embedding_digest": "d" * 64, "reranker_digest": "e" * 64},
        },
        "generation": {"model_digest": MODEL, "evaluation": {"model_digest": "f" * 64, "policy_version": "cited-claims-nli-v1"}},
    }
    if v2:
        cfg["generation"]["policy"] = generation_v2.POLICY
    ref = retrieval.RagConfig.model_validate(cfg)
    citation = {
        "document_id": cfg["document_id"],
        "version": "1",
        "filename": "synthetic.txt",
        "index_digest": "b" * 64,
        "chunk_id": "chunk1",
        "ordinal": 0,
        "chunk_sha256": retrieval.digest("保修12个月。"),
        "start": 0,
        "end": 9,
        "text": "保修12个月。",
    }
    return retrieval.RetrievalResult(
        ref,
        retrieval.digest(QUERY),
        [citation] if matched else [],
        "retrieval only" if matched else retrieval.NO_MATCH,
        {"schema": "local-neural-rag-v3", "algorithm": "neural-unit-only", "index": "c" * 64},
    )


def native(prompt, answer):
    b = generation_v2.backend
    raw = b.canonical({"answer": answer}) + "\n[end of text]"
    return {
        **b.parse_native_output(raw),
        "generation_contract": b.POLICY,
        "template_version": b.TEMPLATE_VERSION,
        "model_manifest_digest": MODEL,
        "prompt_sha256": retrieval.digest(prompt),
        "schema_sha256": b.sha256(b.canonical(b.sampling_schema())),
        "sampling_schema_sha256": b.sha256(b.canonical(b.sampling_schema())),
        "validation_schema_sha256": b.sha256(b.canonical(b.validation_schema())),
        "sampling_adaptation_policy": b.SAMPLING_ADAPTATION_POLICY,
        "input_tokens": 100,
        "output_tokens": 15,
        "preflight_input_tokens": 100,
        "finish_reason": "eos",
        "termination_evidence": "cli-eog-stdout-v2",
        "fresh_inference": True,
        "native_schema_sampling": True,
    }


@pytest.fixture
async def actual(monkeypatch):
    current = retrieved()
    monkeypatch.setattr(generation_v2, "validate_reference", lambda _: deepcopy(MANIFEST))

    async def generate(prompt, _digest):
        return native(prompt, "保修12个月。[1]")

    monkeypatch.setattr(generation_v2.backend, "generate_async", generate)
    result = await generation_v2.complete(current, QUERY, PERSONA)
    return current, result


def test_legacy_generation_reference_stays_byte_shape_and_dispatch():
    current = retrieved(v2=False)
    assert generation_policy.module_for(current.reference) is generation
    assert "policy" not in current.reference.generation.model_dump()
    assert q.stable_evidence({"schema": "other", "answer_sha256": "old"}) == {"schema": "other", "answer_sha256": "old"}
    legacy = {
        "schema": "local-generative-rag-v4",
        "answer_sha256": "answer",
        "generation": {"answer_sha256": "answer", "output_tokens": 1, "citation_refs": [1], "prompt_sha256": "keep", "input_tokens": 3},
    }
    assert q.stable_evidence(legacy) == {"schema": "local-generative-rag-v4", "generation": {"prompt_sha256": "keep", "input_tokens": 3}}


async def test_v2_pipeline_native_pins_checked_without_second_generation(actual, monkeypatch):
    current, result = actual
    seen = []

    async def expected(*args, **kwargs):
        seen.append(kwargs)
        return current

    async def forbidden(*args, **kwargs):
        pytest.fail("Original Run validation must never generate a second answer")

    async def assess(*args, **kwargs):
        assert args[2] == result.answer
        return {"schema": "semantic-unit", "passed": False, "status": "unknown"}

    async def recheck(*args, **kwargs):
        seen.append("rechecked")

    monkeypatch.setattr(q, "expected", expected)
    monkeypatch.setattr(generation_v2.backend, "generate_async", forbidden)
    monkeypatch.setattr(q, "assess", assess)
    monkeypatch.setattr(q, "recheck", recheck)
    agent = SimpleNamespace(config={"synthetic_rag": current.reference.model_dump(mode="json")}, system_prompt=PERSONA)
    events = [
        SimpleNamespace(type="rag.retrieved", seq=1, payload=result.payload()),
        SimpleNamespace(
            type="model.response",
            seq=2,
            payload={"text": result.answer, "usage": {"model": MANIFEST["model_id"], "input_tokens": 100, "output_tokens": 15}},
        ),
    ]
    output = await q.validate_run(None, agent, None, QUERY, events)
    assert seen[0]["generate"] is False and seen[-1] == "rechecked"
    assert output["generation"]["termination_evidence"] == "cli-eog-stdout-v2"
    assert output["quality_evaluation"]["status"] == "unknown"
    assert "text" not in output["citations"][0] and "filename" not in output["citations"][0]


async def test_v2_stable_projection_allows_only_real_output_changes(actual):
    _, result = actual
    old = result.payload()
    changed = deepcopy(old)
    g = changed["generation"]
    changed["answer_sha256"] = g["answer_sha256"] = "1" * 64
    g.update(
        output_tokens=16,
        stdout_sha256="2" * 64,
        raw_output_sha256="2" * 64,
        native_json_sha256="3" * 64,
        transport_end_marker_removed=False,
        termination_evidence="cli-eog-stderr-v2",
    )
    assert q.stable_evidence(old) == q.stable_evidence(changed)
    assert old == result.payload()  # source evidence is never edited by projection


@pytest.mark.parametrize(
    "key,value",
    [
        ("source_binding_sha256", "1" * 64),
        ("prompt_sha256", "1" * 64),
        ("template_version", "wrong"),
        ("policy", "wrong"),
        ("model_digest", "1" * 64),
        ("schema_sha256", "1" * 64),
        ("sampling_schema_sha256", "1" * 64),
        ("validation_schema_sha256", "1" * 64),
        ("fresh_inference", False),
        ("native_schema_sampling", 1),
        ("postprocessing_repair", 0),
        ("preflight_input_tokens", True),
        ("preflight_input_tokens", 1800),
        ("input_tokens", 0),
        ("output_tokens", 256),
        ("termination_evidence", "pretend_eos"),
        ("transport_end_marker_removed", False),
        ("finish_reason", "length"),
        ("citation_refs", [2]),
        ("raw_output", "must not be stored"),
    ],
)
async def test_bad_v2_original_run_evidence_is_never_projected_into_success(actual, key, value):
    current, result = actual
    payload = result.payload()
    payload["generation"][key] = value
    with pytest.raises(HTTPException) as exc:
        q.validate_v2_run_evidence(payload, current, QUERY, PERSONA, result.answer)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("change", ["source", "query", "persona", "answer", "evaluation", "manifest"])
async def test_actual_source_prompt_answer_and_model_binding_exact(actual, change, monkeypatch):
    current, result = actual
    payload = result.payload()
    query, persona, answer = QUERY, PERSONA, result.answer
    if change == "source":
        current = deepcopy(current)
        current.citations[0]["text"] = "保修36个月。"
    if change == "query":
        query = "是否免费？"
    if change == "persona":
        persona = "changed"
    if change == "answer":
        answer = "保修36个月。[1]"
    if change == "evaluation":
        payload["generation"]["evaluation"]["model_digest"] = "1" * 64
    if change == "manifest":
        monkeypatch.setattr(generation_v2, "validate_reference", lambda _: MANIFEST | {"model_id": "changed"})
    with pytest.raises(HTTPException):
        q.validate_v2_run_evidence(payload, current, query, persona, answer)


async def test_reuse_preflight_binds_v2_template_source_and_schema_without_generation(actual, monkeypatch):
    current, result = actual
    payload = q.metadata(result.payload())
    payload["quality_evaluation"] = {"policy_digest": "7" * 64}
    case = {"input": QUERY, "rag_evidence": payload}
    assert reuse.compare_case(case, current, PERSONA, {"policy_digest": "7" * 64}) == []
    case["rag_evidence"]["generation"]["template_version"] = "changed"
    reasons = reuse.compare_case(case, current, PERSONA, {"policy_digest": "7" * 64})
    assert "GENERATION_POLICY_OR_TEMPLATE_CHANGED" in reasons and "GENERATION_EVIDENCE_INVALID" in reasons


async def test_v2_no_match_never_invents_native_evidence(monkeypatch):
    current = retrieved(matched=False)
    monkeypatch.setattr(generation_v2, "validate_reference", lambda _: MANIFEST)

    async def forbidden(*args):
        pytest.fail("No-match may not call the model")

    monkeypatch.setattr(generation_v2.backend, "generate_async", forbidden)
    result = await generation_v2.complete(current, QUERY, PERSONA)
    q.validate_v2_run_evidence(result.payload(), current, QUERY, PERSONA, result.answer)
    assert "fresh_inference" not in result.payload()["generation"]
    assert result.payload()["generation"]["status"] == "no_match"


async def test_expected_v2_retrieval_only_preserves_current_authorization_checks(actual, monkeypatch):
    from contextlib import asynccontextmanager
    from dataclasses import replace

    from runtime.rag import ingestion

    current, _ = actual
    seen = []
    principal = SimpleNamespace(tenant_id="default", subject="human:alice", token=uuid4().hex)
    agent = SimpleNamespace(tenant_id="default", config={"synthetic_rag": current.reference.model_dump(mode="json")}, system_prompt=PERSONA)
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(q.auth, "settings", replace(q.auth.settings, runtime_env="dev", auth_required=True))
    monkeypatch.setattr(q, "bounded", lambda _: None)

    async def authorized(*args):
        seen.append("current_acl")
        return SimpleNamespace()

    async def load(*args):
        seen.append("source_integrity")
        return SimpleNamespace(), []

    async def identity(*args):
        seen.append("current_human")
        return principal

    async def forbidden(*args):
        pytest.fail("Read-only quality source reconstruction cannot call generation")

    @asynccontextmanager
    async def session():
        yield SimpleNamespace()

    monkeypatch.setattr(ingestion, "authorized_document", authorized)
    monkeypatch.setattr(ingestion, "load_verified_document", load)
    monkeypatch.setattr(q.execution, "current_principal", identity)
    monkeypatch.setattr(q.retrieval, "search_document", lambda *args: current)
    monkeypatch.setattr(q.db, "SessionLocal", session)
    monkeypatch.setattr(generation_v2.backend, "generate_async", forbidden)
    result = await q.expected(None, agent, principal, QUERY, generate=False)
    assert result is current
    assert seen == ["current_acl", "source_integrity", "current_human", "current_acl", "source_integrity"]


@pytest.mark.parametrize("mutation", ["schema", "algorithm", "bool_matched", "no_citations", "bad_termination_type", "missing_proof"])
async def test_v2_bad_shape_fails_before_volatile_projection(actual, mutation):
    _, result = actual
    payload = result.payload()
    if mutation == "schema":
        payload["schema"] = generation.SCHEMA
    if mutation == "algorithm":
        payload["algorithm"] = "other"
    if mutation == "bool_matched":
        payload["matched"] = 1
    if mutation == "no_citations":
        payload["citations"] = []
    if mutation == "bad_termination_type":
        payload["generation"]["termination_evidence"] = {}
    if mutation == "missing_proof":
        del payload["generation"]["native_json_sha256"]
    with pytest.raises(HTTPException):
        q.validate_v2_generation(payload)


async def test_reuse_refuses_switching_v2_capture_to_legacy_profile(actual):
    current, result = actual
    old = q.metadata(result.payload())
    current.reference.generation = retrieval.GenerationConfig(model_digest=MODEL, evaluation=current.reference.generation.evaluation)
    reasons = reuse.compare_case({"input": QUERY, "rag_evidence": old}, current, PERSONA, None)
    assert "EXECUTION_PROFILE_CHANGED" in reasons
    assert "GENERATION_PROMPT_CHANGED" in reasons


@pytest.mark.parametrize("mutation", ["model", "input_bool", "output_changed", "missing_usage"])
async def test_actual_run_usage_must_equal_native_generation_evidence(actual, monkeypatch, mutation):
    current, result = actual

    async def expected(*args, **kwargs):
        return current

    async def no_assess(*args, **kwargs):
        pytest.fail("Invalid actual native usage must fail before NLI")

    monkeypatch.setattr(q, "expected", expected)
    monkeypatch.setattr(q, "assess", no_assess)
    agent = SimpleNamespace(config={"synthetic_rag": current.reference.model_dump(mode="json")}, system_prompt=PERSONA)
    usage = {"model": MANIFEST["model_id"], "input_tokens": 100, "output_tokens": 15}
    if mutation == "model":
        usage["model"] = "other-model"
    if mutation == "input_bool":
        usage["input_tokens"] = True
    if mutation == "output_changed":
        usage["output_tokens"] = 16
    response = {"text": result.answer, "usage": usage}
    if mutation == "missing_usage":
        del response["usage"]
    events = [
        SimpleNamespace(type="rag.retrieved", seq=1, payload=result.payload()),
        SimpleNamespace(type="model.response", seq=2, payload=response),
    ]
    with pytest.raises(HTTPException, match="usage evidence mismatch"):
        await q.validate_run(None, agent, None, QUERY, events)
