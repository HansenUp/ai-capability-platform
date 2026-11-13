"""Actual V4 14B evidence/quality dispatch, with native and NLI replaced only in tests."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from runtime.quality import reuse
from runtime.rag import generation, generation_policy, generation_v4, retrieval
from runtime.rag import quality as q

QUERY = "保修多久？"
PERSONA = "根据资料回答"
MODEL = "9" * 64
MANIFEST = {"manifest_digest": MODEL, "model_id": "unit-only-14b-v4"}


def retrieved(*, v4=True, matched=True):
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
    if v4:
        cfg["generation"]["policy"] = generation_v4.POLICY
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


def native(prompt, answer, *, source_count=1, source_binding_sha256):
    b = generation_v4.backend
    raw = b.canonical({"answer": answer}) + "\n[end of text]"
    return {
        **b.parse_native_output(raw, source_count),
        "generation_contract": b.POLICY,
        "template_version": b.TEMPLATE_VERSION,
        "model_manifest_digest": MODEL,
        "prompt_sha256": retrieval.digest(prompt),
        "schema_sha256": b.sha256(b.sampling_grammar(source_count)),
        "sampling_schema_sha256": b.sha256(b.sampling_grammar(source_count)),
        "validation_schema_sha256": b.sha256(b.canonical(b.validation_schema(source_count))),
        "sampling_adaptation_policy": b.SAMPLING_ADAPTATION_POLICY,
        "sampling_format": "gbnf-v1",
        "sampling_grammar_sha256": b.sha256(b.sampling_grammar(source_count)),
        "citation_contract_sha256": b.sha256(b.canonical(b.citation_contract(source_count))),
        "source_count": source_count,
        "allowed_citation_refs": list(range(1, source_count + 1)),
        "source_binding_sha256": source_binding_sha256,
        "input_tokens": 100,
        "output_tokens": 15,
        "preflight_input_tokens": 100,
        "finish_reason": "eos",
        "termination_evidence": "cli-eog-stdout-v4",
        "fresh_inference": True,
        "native_schema_sampling": True,
    }


@pytest.fixture
async def actual(monkeypatch):
    current = retrieved()
    monkeypatch.setattr(generation_v4, "validate_reference", lambda _: deepcopy(MANIFEST))

    async def generate(prompt, _digest, **kwargs):
        return native(prompt, "保修12个月。[1]", **kwargs)

    monkeypatch.setattr(generation_v4.backend, "generate_async", generate)
    result = await generation_v4.complete(current, QUERY, PERSONA)
    return current, result


def test_legacy_generation_reference_stays_byte_shape_and_dispatch():
    current = retrieved(v4=False)
    assert generation_policy.module_for(current.reference) is generation
    assert "policy" not in current.reference.generation.model_dump()
    assert q.stable_evidence({"schema": "other", "answer_sha256": "old"}) == {"schema": "other", "answer_sha256": "old"}
    legacy = {
        "schema": "local-generative-rag-v4",
        "answer_sha256": "answer",
        "generation": {"answer_sha256": "answer", "output_tokens": 1, "citation_refs": [1], "prompt_sha256": "keep", "input_tokens": 3},
    }
    assert q.stable_evidence(legacy) == {"schema": "local-generative-rag-v4", "generation": {"prompt_sha256": "keep", "input_tokens": 3}}


async def test_v4_pipeline_native_pins_checked_without_second_generation(actual, monkeypatch):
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
    monkeypatch.setattr(generation_v4.backend, "generate_async", forbidden)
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
    assert output["generation"]["termination_evidence"] == "cli-eog-stdout-v4"
    assert output["quality_evaluation"]["status"] == "unknown"
    assert "text" not in output["citations"][0] and "filename" not in output["citations"][0]


async def test_v4_stable_projection_allows_only_real_output_changes(actual):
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
        termination_evidence="cli-eog-stderr-v4",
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
        ("preflight_input_tokens", 3584),
        ("input_tokens", 0),
        ("output_tokens", 512),
        ("termination_evidence", "pretend_eos"),
        ("transport_end_marker_removed", False),
        ("finish_reason", "length"),
        ("citation_refs", [2]),
        ("raw_output", "must not be stored"),
    ],
)
async def test_bad_v4_original_run_evidence_is_never_projected_into_success(actual, key, value):
    current, result = actual
    payload = result.payload()
    payload["generation"][key] = value
    with pytest.raises(HTTPException) as exc:
        q.validate_v4_run_evidence(payload, current, QUERY, PERSONA, result.answer)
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
        monkeypatch.setattr(generation_v4, "validate_reference", lambda _: MANIFEST | {"model_id": "changed"})
    with pytest.raises(HTTPException):
        q.validate_v4_run_evidence(payload, current, query, persona, answer)


async def test_reuse_preflight_binds_v3_template_source_and_schema_without_generation(actual, monkeypatch):
    current, result = actual
    payload = q.metadata(result.payload())
    payload["quality_evaluation"] = {"policy_digest": "7" * 64}
    case = {"input": QUERY, "rag_evidence": payload}
    assert reuse.compare_case(case, current, PERSONA, {"policy_digest": "7" * 64}) == []
    case["rag_evidence"]["generation"]["template_version"] = "changed"
    reasons = reuse.compare_case(case, current, PERSONA, {"policy_digest": "7" * 64})
    assert "GENERATION_POLICY_OR_TEMPLATE_CHANGED" in reasons and "GENERATION_EVIDENCE_INVALID" in reasons


async def test_v4_no_match_never_invents_native_evidence(monkeypatch):
    current = retrieved(matched=False)
    monkeypatch.setattr(generation_v4, "validate_reference", lambda _: MANIFEST)

    async def forbidden(*args):
        pytest.fail("No-match may not call the model")

    monkeypatch.setattr(generation_v4.backend, "generate_async", forbidden)
    result = await generation_v4.complete(current, QUERY, PERSONA)
    q.validate_v4_run_evidence(result.payload(), current, QUERY, PERSONA, result.answer)
    assert "fresh_inference" not in result.payload()["generation"]
    assert result.payload()["generation"]["status"] == "no_match"


async def test_expected_v4_retrieval_only_preserves_current_authorization_checks(actual, monkeypatch):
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
    monkeypatch.setattr(generation_v4.backend, "generate_async", forbidden)
    result = await q.expected(None, agent, principal, QUERY, generate=False)
    assert result is current
    assert seen == ["current_acl", "source_integrity", "current_human", "current_acl", "source_integrity"]


@pytest.mark.parametrize("mutation", ["schema", "algorithm", "bool_matched", "no_citations", "bad_termination_type", "missing_proof"])
async def test_v4_bad_shape_fails_before_volatile_projection(actual, mutation):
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
        q.validate_v4_generation(payload)


async def test_reuse_refuses_switching_v4_capture_to_legacy_profile(actual):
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


@pytest.mark.parametrize("count", [1, 2, 3])
async def test_actual_source_count_drives_grammar_contract_and_all_allowed_refs(monkeypatch, count):
    current = retrieved()
    base = deepcopy(current.citations[0])
    current = replace(current, citations=[{**base, "chunk_id": "chunk" + str(i), "ordinal": i} for i in range(count)])
    seen = []
    monkeypatch.setattr(generation_v4, "validate_reference", lambda _: MANIFEST)

    async def generate(prompt, _digest, **kwargs):
        seen.append(kwargs)
        return native(prompt, "保修12个月。[" + str(count) + "]", **kwargs)

    monkeypatch.setattr(generation_v4.backend, "generate_async", generate)
    result = await generation_v4.complete(current, QUERY, PERSONA)
    q.validate_v4_run_evidence(result.payload(), current, QUERY, PERSONA, result.answer)
    value = result.payload()["generation"]
    b = generation_v4.backend
    assert seen == [{"source_count": count, "source_binding_sha256": generation_v4.source_binding(current)}]
    assert value["source_count"] == count and value["allowed_citation_refs"] == list(range(1, count + 1))
    assert (
        value["schema_sha256"] == value["sampling_schema_sha256"] == value["sampling_grammar_sha256"] == b.sha256(b.sampling_grammar(count))
    )
    assert value["validation_schema_sha256"] == b.sha256(b.canonical(b.validation_schema(count)))
    assert value["citation_contract_sha256"] == b.sha256(b.canonical(b.citation_contract(count)))
    assert value["citation_refs"] == [count]


@pytest.mark.parametrize(
    "key,value",
    [
        ("source_count", True),
        ("source_count", 2),
        ("source_count", 0),
        ("allowed_citation_refs", [True]),
        ("allowed_citation_refs", [1, 2]),
        ("sampling_format", "json-schema"),
        ("sampling_grammar_sha256", "0" * 64),
        ("citation_contract_sha256", "0" * 64),
    ],
)
async def test_self_reported_count_or_citation_policy_does_not_override_actual_sources(actual, key, value):
    current, result = actual
    payload = result.payload()
    payload["generation"][key] = value
    with pytest.raises(HTTPException):
        q.validate_v4_run_evidence(payload, current, QUERY, PERSONA, result.answer)


@pytest.mark.parametrize(
    "answer", ["保修12个月。", "保修12个月。[2]", "保修12个月。[一]", "保修12个月。[1]另有未引用事实", "\x7f保修12个月。[1]"]
)
async def test_original_answer_must_match_dynamic_contract_without_citation_repair(actual, answer):
    current, result = actual
    payload = result.payload()
    payload["answer_sha256"] = payload["generation"]["answer_sha256"] = retrieval.digest(answer)
    with pytest.raises(HTTPException):
        q.validate_v4_run_evidence(payload, current, QUERY, PERSONA, answer)


async def test_v4_stable_keeps_actual_source_and_grammar_contract(actual):
    _, result = actual
    before = q.stable_evidence(result.payload())
    g = before["generation"]
    assert g["source_count"] == 1 and g["allowed_citation_refs"] == [1]
    for field in [
        "source_binding_sha256",
        "sampling_format",
        "sampling_grammar_sha256",
        "citation_contract_sha256",
        "schema_sha256",
        "sampling_schema_sha256",
        "validation_schema_sha256",
        "policy",
        "generation_contract",
    ]:
        assert field in g
    assert "raw_output_sha256" not in g and "answer_sha256" not in g and "termination_evidence" not in g


async def test_v2_frozen_capture_is_not_reused_as_v4_policy(actual, monkeypatch):
    from test_quality_generation_v2_integration import native as native_v2

    from runtime.rag import generation_v2

    current, _ = actual
    old_reference = current.reference.model_copy(deep=True)
    old_reference.generation = retrieval.GenerationConfigV2(
        model_digest=MODEL, policy="bounded-cited-chat-json-v2", evaluation=current.reference.generation.evaluation
    )
    old_current = replace(current, reference=old_reference)
    monkeypatch.setattr(generation_v2, "validate_reference", lambda _: MANIFEST)

    async def old_generate(prompt, _digest):
        return native_v2(prompt, "保修12个月。[1]") | {"model_manifest_digest": MODEL}

    monkeypatch.setattr(generation_v2.backend, "generate_async", old_generate)
    old_result = await generation_v2.complete(old_current, QUERY, PERSONA)
    old_payload = q.metadata(old_result.payload())
    old_payload["quality_evaluation"] = {"policy_digest": "7" * 64}
    reasons = reuse.compare_case({"input": QUERY, "rag_evidence": old_payload}, current, PERSONA, {"policy_digest": "7" * 64})
    assert "EXECUTION_PROFILE_CHANGED" in reasons
    assert "GENERATION_POLICY_OR_TEMPLATE_CHANGED" in reasons
    assert "GENERATION_EVIDENCE_INVALID" in reasons


@pytest.mark.parametrize("answer", ["资料" * 50 + "。[1]", "甲" * 31 + "。[1]", "保修12个月。[1]\n"])
async def test_v4_answer_contract_finite_short_answer_no_silent_repair(actual, answer):
    current, result = actual
    payload = result.payload()
    # Bind the changed text first, so the finite answer validation itself must reject it.
    payload["answer_sha256"] = retrieval.digest(answer)
    payload["generation"]["answer_sha256"] = retrieval.digest(answer)
    with pytest.raises(HTTPException):
        q.validate_v4_run_evidence(payload, current, QUERY, PERSONA, answer)


def test_v4_limits_are_independent_of_v3():
    from runtime.rag import generation_v3

    assert generation_v4.backend.MAX_ANSWER_CHARACTERS == 100
    assert generation_v4.backend.CONTEXT_TOKENS == 4096
    assert generation_v4.backend.MAX_OUTPUT_TOKENS == 512
    assert generation_v4.POLICY != generation_v3.POLICY
    assert generation_v4.SCHEMA != generation_v3.SCHEMA


async def test_v3_original_proof_cannot_be_relabelled_as_v4(actual, monkeypatch):
    from test_quality_generation_v3_integration import native as old_native

    from runtime.rag import generation_v3

    current, _ = actual
    old_reference = current.reference.model_copy(deep=True)
    old_reference.generation = retrieval.GenerationConfigV3(
        model_digest=MODEL, policy=generation_v3.POLICY, evaluation=current.reference.generation.evaluation
    )
    old_current = replace(current, reference=old_reference)
    monkeypatch.setattr(generation_v3, "validate_reference", lambda _: MANIFEST)

    async def old_generate(prompt, _digest, **kw):
        return old_native(prompt, "保修12个月。[1]", **kw) | {"model_manifest_digest": MODEL}

    monkeypatch.setattr(generation_v3.backend, "generate_async", old_generate)
    old_result = await generation_v3.complete(old_current, QUERY, PERSONA)
    with pytest.raises(HTTPException):
        q.validate_v4_run_evidence(old_result.payload(), current, QUERY, PERSONA, old_result.answer)
    prior = {"input": QUERY, "rag_evidence": q.metadata(old_result.payload())}
    assert "EXECUTION_PROFILE_CHANGED" in reuse.compare_case(prior, current, PERSONA, None)
