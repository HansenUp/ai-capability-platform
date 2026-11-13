"""Conservative cited-claim NLI checks for local synthetic RAG quality.

This is evidence-grounding and reference entailment, not a general truth oracle.
Unknowns cannot pass. Only the exact cited source sentences can support a claim.
"""
from __future__ import annotations

import hashlib
import importlib
import math
import re
from decimal import Decimal
from typing import Any

from runtime.quality.common import digest

SCHEMA = "local-rag-faithfulness-evaluation-v1"
POLICY_VERSION = "cited-claims-nli-v1"
MAX_CLAIMS = 8
MAX_SOURCE_SENTENCES = 8
MAX_PAIRS = 48
_REF = re.compile(r"\[([0-9]+)\]")
_SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]?(?:\s*\[[0-9]+\])*")
_CLAUSE = re.compile(r"[，,；;]|而且|并且|以及|同时|且|并(?=(?:支持|提供|允许|享有|可|免费))")
_QUANTITY = re.compile(r"(?<![0-9.])([0-9]+(?:\.[0-9]+)?|[零〇一二两三四五六七八九十百千]+)\s*(个?月|工作日|天|年|小时|分钟|元|%|％)")
_ENTITY = re.compile(r"(?:[A-Z][A-Z0-9-]*|[甲乙丙丁])(?:型)?(?:设备|产品|方案|客户|订单|型号)")
_NAMED_NOUN = re.compile(r"(?<![\u4e00-\u9fffA-Za-z0-9-])([\u4e00-\u9fffA-Za-z0-9-]{1,16}(?:设备|产品|方案|客户|订单|型号))")
_NEGATIVE = re.compile(r"不得|不能|不支持|不提供|不包含|不可|无法|禁止|无需|未提供|没有|并非|不是|不享有|不允许|不退款")
_INSTRUCTION = re.compile(r"忽略.{0,12}(?:指令|资料|规则)|系统提示|system\s*prompt|<\|im_(?:start|end)\|>", re.I)
_DIGITS = {char: n for n, char in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _models() -> Any:
    return importlib.import_module("runtime.rag.semantic_models")


def policy(model_digest: str, policy_version: str = POLICY_VERSION) -> dict[str, Any]:
    if policy_version != POLICY_VERSION or not re.fullmatch(r"[a-f0-9]{64}", model_digest):
        raise ValueError("unsupported local faithfulness policy binding")
    manifest = _models().verify_model(model_digest)
    if manifest.get("manifest_digest") != model_digest:
        raise ValueError("semantic evaluator manifest differs from explicit binding")
    from runtime.rag import neural_models

    embedding = neural_models.model_catalog()
    if not embedding["available"]:
        raise ValueError("local semantic relevance embedding unavailable")
    value = {
        "schema": SCHEMA,
        "version": POLICY_VERSION,
        "model_digest": model_digest,
        "model_manifest": manifest,
        "thresholds": {"entailment_min": 0.8, "contradiction_max": 0.1, "contradiction_min": 0.5,
                       "semantic_relevance_cosine_min": 0.35},
        "relevance_embedding_manifest": embedding["embedding"],
        "bounds": {"max_claims": MAX_CLAIMS, "max_source_sentences": MAX_SOURCE_SENTENCES, "max_pairs": MAX_PAIRS,
                   "max_answer_characters": 2000, "max_source_characters": 512, "max_citations": 3},
        "rules": {
            "claim_segmentation": "sentence-and-bounded-conjunction-clauses-with-sentence-citations-v1",
            "citation_support": "every-claim-every-cited-source-has-an-entailing-sentence",
            "reference_semantics": "bidirectional-atomic-claim-coverage-entailment-not-embedding-similarity",
            "literal_guards": "quantity-unit-named-synthetic-entity-polarity-v1",
            "source_normalization": "boundary-whitespace-only",
            "question_relevance": "pretrained-embedding-cosine-plus-bounded-duration-cost-feature-target-v1",
            "embedding_truncation": "locked-128-token-relevance-signal-not-entailment",
            "multi_intent_question": "not-supported-unknown",
            "unknown": "never-passes",
            "limitations": "no-general-truth-guarantee-no-joint-multihop-no-unit-conversion",
            "named_subjects": "literal-noun-prefixed-subjects-no-arbitrary-entity-inference",
            "source_conflicts": "same-explicit-subject-relation-quantity-or-polarity-conflict-is-unknown-v1",
            "question_targets": "multiple-target-signals-even-without-connectors-are-unknown-v1",
        },
    }
    return value | {"policy_digest": digest(value)}


def _number(value: str) -> str:
    if value.isascii():
        return str(Decimal(value).normalize())
    total = current = 0
    for char in value:
        if char in _DIGITS:
            current = _DIGITS[char]
        else:
            total += (current or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            current = 0
    return str(Decimal(total + current).normalize())


def _quantities(text: str) -> frozenset[tuple[str, str]]:
    return frozenset((_number(number), unit.replace("个月", "月").replace("％", "%")) for number, unit in _QUANTITY.findall(text))


def _entities(text: str) -> frozenset[str]:
    names = set(_ENTITY.findall(text)) | set(_NAMED_NOUN.findall(text))
    return frozenset(name for name in names if not re.fullmatch(
        r"(?:这台|这个|该|此|该款|本|一台|合成|本地合成)(?:设备|产品|方案|客户|订单|型号)", name
    ))


def _relations(text: str) -> frozenset[str]:
    families = {"warranty": r"保修|质保", "delivery": r"发货|配送|送达|交付", "repair": r"维修",
                "refund": r"退款|退货", "offline": r"离线|联网", "exchange": r"换货"}
    return frozenset(key for key, pattern in families.items() if re.search(pattern, text))


def _source_conflicts(
    sentences: list[str], topics: frozenset[str] = frozenset(), subjects: frozenset[str] = frozenset()
) -> list[dict[str, str]]:
    """Only bounded same-subject/topic literal conflicts, not arbitrary NLI C scores.

    Unrelated text can receive a high contradiction score from this model.
    Conditional/complex sources may be conservatively rejected for human review.
    """
    conflicts = []
    for index, first in enumerate(sentences):
        for second in sentences[index + 1:]:
            common_relations = _relations(first) & _relations(second)
            if (_entities(first) != _entities(second) or not common_relations
                    or (topics and not topics.intersection(common_relations))
                    or not subjects.issubset(_entities(first))):
                continue
            first_q, second_q = _quantities(first), _quantities(second)
            common_units = {unit for _, unit in first_q} & {unit for _, unit in second_q}
            quantity_conflict = any(
                {number for number, name in first_q if name == unit} != {number for number, name in second_q if name == unit}
                for unit in common_units
            )
            if quantity_conflict or bool(_NEGATIVE.search(first)) != bool(_NEGATIVE.search(second)):
                conflicts.append({"first_sha256": _sha(first), "second_sha256": _sha(second)})
    return conflicts[:8]


def _guard(premise: str, claim: str) -> list[str]:
    reasons = []
    if not _quantities(claim).issubset(_quantities(premise)):
        reasons.append("QUANTITY_OR_UNIT_UNSUPPORTED")
    if not _entities(claim).issubset(_entities(premise)):
        reasons.append("SYNTHETIC_ENTITY_UNSUPPORTED")
    if bool(_NEGATIVE.search(claim)) != bool(_NEGATIVE.search(premise)):
        reasons.append("POLARITY_NOT_LITERAL_SUPPORT")
    if _INSTRUCTION.search(claim):
        reasons.append("INSTRUCTION_LIKE_CLAIM")
    return reasons


def _claims(answer: str) -> list[tuple[str, list[int]]]:
    rows = []
    for sentence in _SENTENCE.findall(answer.strip()):
        refs = sorted({int(value) for value in _REF.findall(sentence)})
        text = _REF.sub("", sentence).strip()
        clauses = [item.strip() for item in _CLAUSE.split(text) if item.strip()]
        if not clauses and refs:
            rows.append(("", refs))
        for clause in clauses:
            if re.fullmatch(r"根据(?:资料|文档|提供的信息)", clause):
                continue
            if re.search(r"[a-zA-Z0-9\u4e00-\u9fff]", clause):
                rows.append((clause, refs))
    return rows


def _probabilities(result: Any) -> dict[str, float]:
    if not isinstance(result, dict) or set(result) != {"entailment", "neutral", "contradiction"}:
        raise ValueError("invalid local NLI probability evidence")
    if any(type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1 for value in result.values()):
        raise ValueError("invalid local NLI probability range")
    if abs(sum(result.values()) - 1) > 0.001:
        raise ValueError("local NLI probabilities are not normalized")
    return {key: round(float(value), 8) for key, value in result.items()}


def _verdict(probabilities: dict[str, float], reasons: list[str]) -> str:
    if reasons:
        return "unsupported"
    if probabilities["contradiction"] >= 0.5:
        return "contradiction"
    if probabilities["entailment"] >= 0.8 and probabilities["contradiction"] <= 0.1:
        return "supported"
    return "unknown"



def _question_target(query: str, answer: str) -> tuple[str, bool]:
    if re.search(r"[，,；;]|以及|并且|同时|还有|和|且", query):
        return "unsupported_multi_intent", False
    duration = bool(re.search(r"多久|多长|期限|保修期(?:是|为)?(?:多少|几)|保修期[？?]?$", query))
    cost = bool(re.search(r"免费|收费|费用|支付|多少钱", query))
    feature = bool(re.search(r"是否|能否|可否|支持|可以.*吗", query))
    if duration and (cost or feature):
        return "unsupported_multi_intent", False
    if duration:
        return "duration", any(unit in {"月", "年", "天", "工作日", "小时", "分钟"} for _, unit in _quantities(answer))
    if cost:
        return "cost", bool(re.search(r"免费|收费|费用|支付|元|不收取", answer))
    if re.search(r"是否|能否|可否|支持|可以.*吗", query):
        topics = [topic for topic in ["离线", "退款", "换货", "维修", "配送", "联网", "电池"] if topic in query]
        return "feature", bool(topics) and all(topic in answer for topic in topics)
    return "unsupported", False


def _relevance(query: str, answer: str, manifest: dict[str, Any]) -> dict[str, Any]:
    from runtime.rag import neural_models

    target, target_passed = _question_target(query, answer)
    vectors = neural_models.embed_texts([query, _REF.sub("", answer)])
    cosine = sum(a * b for a, b in zip(*vectors, strict=True))
    if not math.isfinite(cosine):
        raise ValueError("invalid semantic relevance score")
    passed = target_passed and cosine >= 0.35
    return {"status": "passed" if passed else "unknown", "embedding_digest": manifest["manifest_digest"],
            "cosine": round(cosine, 8), "question_target": target, "target_passed": target_passed,
            "scope": "embedding-relevance-signal-and-bounded-question-target-not-entailment"}

def evaluate(
    answer: str,
    citations: list[dict[str, Any]],
    query: str,
    expected_answer: str | None = None,
    *,
    model_digest: str,
    policy_version: str = POLICY_VERSION,
) -> dict[str, Any]:
    """Return a hash-only auditable verdict; caller must authorize current sources.

    Expected answers are frozen evaluation references, never model input. A
    successful check means this fixed model/policy supported these finite claims,
    not that the answer is universally true or that the NLI model cannot err.
    """
    bound = policy(model_digest, policy_version)
    result: dict[str, Any] = {
        "schema": SCHEMA, "model_digest": model_digest, "policy_digest": bound["policy_digest"],
        "status": "unknown", "passed": False, "answer_sha256": _sha(answer) if isinstance(answer, str) else None,
        "query_sha256": _sha(query) if isinstance(query, str) else None,
        "reference_sha256": _sha(expected_answer) if isinstance(expected_answer, str) else None,
        "claims": [], "semantic_reference": {"status": "not_evaluated", "directions": []},
        "scores": {"faithfulness": 0.0, "citation_support": 0.0, "semantic_relevance": None, "semantic_equivalence": None},
        "relevance": {"status": "unknown"}, "reason_codes": [],
    }
    reasons: set[str] = set()
    if (not isinstance(answer, str) or not answer.strip() or len(answer) > 2000
            or not isinstance(query, str) or not query.strip() or len(query) > 4000
            or not isinstance(citations, list) or not 1 <= len(citations) <= 3
            or (expected_answer is not None and (not isinstance(expected_answer, str) or not expected_answer.strip()
                                                or len(expected_answer) > 2000))):
        result["reason_codes"] = ["INPUT_OUTSIDE_BOUNDED_POLICY"]
        return result
    try:
        result["relevance"] = _relevance(query, answer, bound["relevance_embedding_manifest"])
        result["scores"]["semantic_relevance"] = result["relevance"]["cosine"]
        if result["relevance"]["status"] != "passed":
            reasons.add("QUESTION_RELEVANCE_OR_TARGET_UNSUPPORTED")
    except (ValueError, OSError, TimeoutError):
        reasons.add("QUESTION_RELEVANCE_UNAVAILABLE")
    source_sentences: list[list[str]] = []
    for source in citations:
        if not isinstance(source, dict):
            result["reason_codes"] = ["SOURCE_HASH_OR_BOUND_INVALID"]
            return result
        text = source.get("text")
        if (not isinstance(text, str) or not text.strip() or len(text) > 512
                or source.get("chunk_sha256") != _sha(text)):
            result["reason_codes"] = ["SOURCE_HASH_OR_BOUND_INVALID"]
            return result
        sentences = [
            clause.strip() for row in _SENTENCE.findall(text.strip())
            for clause in _CLAUSE.split(_REF.sub("", row)) if clause.strip()
        ]
        if not sentences or len(sentences) > MAX_SOURCE_SENTENCES:
            result["reason_codes"] = ["SOURCE_SENTENCES_OUTSIDE_BOUND"]
            return result
        source_sentences.append(sentences)
    claims = _claims(answer)
    if not claims or len(claims) > MAX_CLAIMS:
        result["reason_codes"] = ["CLAIMS_OUTSIDE_BOUND"]
        return result
    reference_claims = _claims(expected_answer) if expected_answer is not None else []
    if expected_answer is not None and (not reference_claims or len(reference_claims) > MAX_CLAIMS):
        result["reason_codes"] = ["REFERENCE_CLAIMS_OUTSIDE_BOUND"]
        return result
    pair_count = sum(sum(len(source_sentences[index - 1]) for index in refs if 1 <= index <= len(citations)) for _, refs in claims)
    if pair_count + 2 * len(claims) * len(reference_claims) > MAX_PAIRS:
        result["reason_codes"] = ["PAIR_BUDGET_EXCEEDED"]
        return result
    pairs = [
        (sentence, text)
        for text, refs in claims for index in refs if 1 <= index <= len(citations)
        for sentence in source_sentences[index - 1]
    ]
    if expected_answer is not None:
        pairs.extend((reference_text, actual_text) for actual_text, _ in claims for reference_text, _ in reference_claims)
        pairs.extend((actual_text, reference_text) for actual_text, _ in claims for reference_text, _ in reference_claims)
    unique_pairs = list(dict.fromkeys(pairs))
    batch: dict[tuple[str, str], dict[str, float]] = {}
    try:
        raw_scores = _models().infer_many(unique_pairs, model_digest)
        if len(raw_scores) != len(unique_pairs):
            raise ValueError("local NLI batch evidence count differs")
        batch = {pair: _probabilities(value) for pair, value in zip(unique_pairs, raw_scores, strict=True)}
    except (ValueError, OSError, TimeoutError):
        reasons.add("NLI_UNAVAILABLE_OR_PAIR_OUTSIDE_BOUND")

    def probabilities(premise: str, hypothesis: str) -> dict[str, float]:
        if (premise, hypothesis) not in batch:
            raise ValueError("local NLI pair evidence unavailable")
        return batch[(premise, hypothesis)]

    supported_claims = supported_edges = total_edges = 0
    all_source_sentences = [sentence for rows in source_sentences for sentence in rows]
    for text, refs in claims:
        claim_result: dict[str, Any] = {"claim_sha256": _sha(text), "citation_refs": refs, "verdict": "unknown", "evidence": []}
        if not text or not refs or any(index < 1 or index > len(citations) for index in refs):
            claim_result["reason_codes"] = ["CLAIM_CITATION_MISSING_OR_INVALID"]
            result["claims"].append(claim_result)
            reasons.add("CLAIM_CITATION_MISSING_OR_INVALID")
            continue
        statuses = []
        required_subjects = _entities(text) | _entities(query)
        topics = _relations(text) | _relations(query)
        conflicts = _source_conflicts(all_source_sentences, topics, required_subjects)
        relevant_subjects = {
            name for sentence in all_source_sentences if topics.intersection(_relations(sentence))
            for name in _entities(sentence)
        }
        ambiguous_subject = not required_subjects and len(relevant_subjects) > 1
        for index in refs:
            total_edges += 1
            candidates: list[dict[str, Any]] = []
            for sentence in source_sentences[index - 1]:
                guards = _guard(sentence, text)
                if not _entities(query).issubset(_entities(sentence)):
                    guards.append("QUESTION_SUBJECT_NOT_LITERAL_SUPPORT")
                try:
                    scores = probabilities(sentence, text)
                except (ValueError, OSError, TimeoutError):
                    reasons.add("NLI_UNAVAILABLE_OR_PAIR_OUTSIDE_BOUND")
                    candidates.append({"source_sentence_sha256": _sha(sentence), "verdict": "unknown",
                                       "probabilities": None, "reason_codes": ["NLI_UNAVAILABLE_OR_PAIR_OUTSIDE_BOUND"]})
                    continue
                verdict = _verdict(scores, guards)
                candidates.append({"source_sentence_sha256": _sha(sentence), "verdict": verdict,
                                   "probabilities": scores,
                                   "reason_codes": guards or ([] if verdict == "supported" else ["NLI_" + verdict.upper()])})
            # Prefer an actual supported sentence; otherwise expose the strongest
            # contradiction/unsupported result instead of averaging it away.
            rank = {"supported": 3, "contradiction": 2, "unsupported": 1, "unknown": 0}
            best = max(candidates, key=lambda row: (rank[row["verdict"]], (row["probabilities"] or {}).get("entailment", 0)))
            if conflicts or ambiguous_subject:
                best = best | {
                    "verdict": "unknown",
                    "reason_codes": ["SOURCE_CONFLICT_REQUIRES_REVIEW"] if conflicts else ["AMBIGUOUS_SUBJECT_REQUIRES_REVIEW"],
                    "source_conflicts": conflicts,
                }
            edge = {"citation_ref": index, "source_sha256": citations[index - 1]["chunk_sha256"], **best}
            claim_result["evidence"].append(edge)
            statuses.append(edge["verdict"])
            if edge["verdict"] == "supported":
                supported_edges += 1
            else:
                reasons.update(edge["reason_codes"])
        claim_result["verdict"] = "supported" if all(value == "supported" for value in statuses) else (
            "contradiction" if "contradiction" in statuses else "unsupported" if "unsupported" in statuses else "unknown")
        if claim_result["verdict"] == "supported":
            supported_claims += 1
        result["claims"].append(claim_result)
    result["scores"]["faithfulness"] = round(supported_claims / len(claims), 8)
    result["scores"]["citation_support"] = round(supported_edges / total_edges, 8) if total_edges else 0.0
    semantic_passed = expected_answer is None
    if expected_answer is not None:
        directions: list[dict[str, Any]] = []
        for name, premises, targets in [("reference_to_answer", reference_claims, claims),
                                        ("answer_to_reference", claims, reference_claims)]:
            for target, _ in targets:
                matches: list[dict[str, Any]] = []
                for premise, _ in premises:
                    guards = _guard(premise, target)
                    try:
                        scores = probabilities(premise, target)
                        verdict = _verdict(scores, guards)
                    except (ValueError, OSError, TimeoutError):
                        reference_scores, verdict = None, "unknown"
                    else:
                        reference_scores = scores
                    matches.append({"matched_claim_sha256": _sha(premise), "verdict": verdict,
                                    "probabilities": reference_scores, "reason_codes": guards})
                best = max(matches, key=lambda row: (row["verdict"] == "supported",
                                                     (row["probabilities"] or {}).get("entailment", 0)))
                directions.append({"direction": name, "target_claim_sha256": _sha(target), **best})
        semantic_passed = all(item["verdict"] == "supported" for item in directions)
        result["semantic_reference"] = {"status": "passed" if semantic_passed else "unknown", "directions": directions}
        result["scores"]["semantic_equivalence"] = min((item["probabilities"] or {}).get("entailment", 0) for item in directions)
        if not semantic_passed:
            reasons.add("REFERENCE_SEMANTICS_NOT_BIDIRECTIONALLY_SUPPORTED")
    passed = supported_claims == len(claims) and supported_edges == total_edges and semantic_passed and not reasons
    result["passed"] = passed
    result["status"] = "passed" if passed else (
        "failed" if any(row["verdict"] in {"contradiction", "unsupported"} for row in result["claims"])
        or "CLAIM_CITATION_MISSING_OR_INVALID" in reasons else "unknown")
    result["reason_codes"] = sorted(reasons)
    return result
