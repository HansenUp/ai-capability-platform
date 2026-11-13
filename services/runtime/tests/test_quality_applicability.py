"""V1 deterministic applicability and immutable report binding; zero model calls."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from runtime.rag import faithfulness
from runtime.rag import quality_applicability as a


def binding(**changes):
    return a.QualityBinding(
        tenant_id="default",
        subject="human:alice",
        agent_id="synthetic",
        agent_version="1",
        source_run_id="run_real",
        source_digest="a" * 64,
        snapshot_digest="b" * 64,
        evaluation_model_digest="a" * 64,
        evaluation_policy_digest="b" * 64,
        **changes,
    )


def evaluation(answer="保修12个月。[1]", query="保修多久？", reference=None, **updates):
    value = {
        "schema": faithfulness.SCHEMA,
        "model_digest": "a" * 64,
        "policy_digest": "b" * 64,
        "status": "unknown",
        "passed": False,
        "answer_sha256": a._sha(answer),
        "query_sha256": a._sha(query),
        "reference_sha256": a._sha(reference) if reference is not None else None,
        "reason_codes": [],
    }
    return value | updates


def explain(value, **kwargs):
    return a.explain_result(
        value, source_binding=binding(), current_binding=binding(), query="保修多久？", answer="保修12个月。[1]", **kwargs
    )


def test_applicability_has_no_release_or_evaluation_authority(monkeypatch):
    monkeypatch.setattr(faithfulness, "_models", lambda: pytest.fail("No model verification/inference permitted"))
    x = a.inspect_inputs(query="保修多久？", answer="保修12个月。[1]")
    assert x.status == "applicable_not_evaluated" and x.reason_codes == ()
    assert x.answer_claim_count == 1 and x.max_claims == 8
    assert x.evaluation_status == "not_evaluated"
    assert not x.passed and not x.release_authorized and not x.executes_actions
    assert x.binding is None


@pytest.mark.parametrize("count", [8, 9, 18])
def test_exact_original_parser_claim_count_and_unchanged_eight_limit(count):
    answer = "\n".join("保修12个月。[1]" for _ in range(count))
    assert len(faithfulness._claims(answer)) == count
    x = a.inspect_inputs(query="保修多久？", answer=answer)
    assert x.answer_claim_count == count
    assert ("ANSWER_CLAIM_LIMIT_EXCEEDED" in x.reason_codes) == (count > 8)
    assert x.max_claims == faithfulness.MAX_CLAIMS == 8
    assert x.answer_sha256 == a._sha(answer)


def test_no_claims_is_distinct_from_too_many_claims():
    x = a.inspect_inputs(query="保修多久？", answer="！！！")
    assert x.answer_claim_count == 0
    assert "ANSWER_NO_CLAIMS" in x.reason_codes and "ANSWER_CLAIM_LIMIT_EXCEEDED" not in x.reason_codes


@pytest.mark.parametrize(
    "reference,code,count",
    [("！！！", "REFERENCE_NO_CLAIMS", 0), ("\n".join(["保修12个月。[1]"] * 9), "REFERENCE_CLAIM_LIMIT_EXCEEDED", 9)],
)
def test_reference_diagnosis_is_separate_and_explicit(reference, code, count):
    x = a.inspect_inputs(query="保修多久？", answer="保修12个月。[1]", expected_answer=reference)
    assert code in x.reason_codes and x.reference_claim_count == count
    assert "edit_reference_explicit" in x.recovery_actions


@pytest.mark.parametrize("query", ["保修多久，是否免费？", "保修多久和是否免费？", "保修多久？费用多少？"])
def test_original_composite_question_unsupported_is_not_silently_extended(query):
    x = a.inspect_inputs(query=query, answer="保修12个月且免费。[1]")
    assert x.question_target == "unsupported_multi_intent"
    assert "QUESTION_MULTI_INTENT_UNSUPPORTED" in x.reason_codes
    assert "narrow_question_explicit" in x.recovery_actions
    assert not x.release_authorized


def test_target_absence_is_not_claim_parser_failure():
    x = a.inspect_inputs(query="保修多久？", answer="资料没有说明。[1]")
    assert x.answer_claim_count == 1 and x.reason_codes == ("ANSWER_TARGET_NOT_DETECTED",)


@pytest.mark.parametrize(
    "query,answer,reference",
    [
        ("", "保修12个月。[1]", None),
        ("保修多久？", "", None),
        ("保修多久？", "a" * 2001, None),
        ("a" * 4001, "答案", None),
        ("保修多久？", "答案", ""),
    ],
)
def test_invalid_inputs_never_truncated_or_marked_applicable(query, answer, reference):
    x = a.inspect_inputs(query=query, answer=answer, expected_answer=reference)
    assert x.status == "invalid_input" and x.answer_claim_count is None
    assert x.reason_codes == ("INPUT_OUTSIDE_BOUNDED_POLICY",)


def test_existing_result_not_mutated_and_separate_digest_bound():
    original = evaluation(reason_codes=["CLAIMS_OUTSIDE_BOUND"])
    before = deepcopy(original)
    x = explain(original)
    assert original == before
    assert x.evaluation_reason_codes == ("CLAIMS_OUTSIDE_BOUND",)
    assert x.evaluation_digest and x.binding_digest and x.binding == binding()
    assert x.reason_codes == ()  # Broad historical code is not invented into a count failure.
    assert not x.passed and not x.release_authorized


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", "new-unapproved"),
        ("model_digest", "wrong"),
        ("model_digest", "c" * 64),
        ("policy_digest", "wrong"),
        ("policy_digest", "c" * 64),
        ("answer_sha256", "0" * 64),
        ("query_sha256", "0" * 64),
        ("reference_sha256", "0" * 64),
        ("status", "approved"),
        ("passed", 0),
        ("reason_codes", ["raw secret message"]),
        ("reason_codes", ["PUBLISH_AUTHORIZED"]),
        ("raw_output", "not part of old evaluator schema"),
    ],
)
def test_evaluation_binding_and_safe_reasons_fail_closed(field, value):
    with pytest.raises(ValueError, match="binding invalid"):
        explain(evaluation(**{field: value}))


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "foreign"),
        ("subject", "human:bob"),
        ("agent_id", "different"),
        ("agent_version", "2"),
        ("source_run_id", "run_other"),
        ("source_digest", "c" * 64),
        ("snapshot_digest", "c" * 64),
        ("regression_id", "new"),
        ("report_digest", "c" * 64),
        ("evaluation_model_digest", "c" * 64),
        ("evaluation_policy_digest", "c" * 64),
    ],
)
def test_current_source_or_report_movement_rejects_diagnostic(field, value):
    current = binding().model_copy(update={field: value})
    with pytest.raises(ValueError, match="source binding changed"):
        a.explain_result(evaluation(), source_binding=binding(), current_binding=current, query="保修多久？", answer="保修12个月。[1]")


def test_unknown_policy_and_forged_pass_outside_eight_bound_rejected():
    with pytest.raises(ValueError):
        explain(evaluation(), policy_version="silent-v2")
    answer = "\n".join(["保修12个月。[1]"] * 9)
    with pytest.raises(ValueError, match="contradicts"):
        a.explain_result(
            evaluation(answer=answer, status="passed", passed=True),
            source_binding=binding(),
            current_binding=binding(),
            query="保修多久？",
            answer=answer,
        )


def test_typed_diagnostics_refuse_permission_upgrade_or_extra_raw_field():
    d = a.inspect_inputs(query="保修多久？", answer="保修12个月。[1]").model_dump()
    for patch in [
        {"release_authorized": True},
        {"passed": True},
        {"raw_output": "hidden"},
        {"max_claims": 9},
        {"release_authorized": 0},
        {"max_claims": 8.0},
    ]:
        with pytest.raises(ValidationError):
            a.Applicability.model_validate(d | patch)
