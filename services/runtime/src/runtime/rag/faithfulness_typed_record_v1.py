"""Explicit source-only typed-record serialization plus full-claim NLI, never raw-span or general TXT entailment.

Mode is selected by source/claim structure before inference. Whole-claim scores
remain audit evidence, not a score-dependent fallback for structured sources.
"""

from __future__ import annotations

import importlib
import re
from typing import Any

from runtime.quality.common import digest
from runtime.rag import faithfulness_v2_r2 as previous

SCHEMA = "local-rag-typed-record-nli-evaluation-v1"
POLICY_VERSION = "typed-record-canonical-nli-v1"
POLICY_REVISION = 1
MAX_PAIRS = 48
_sha = previous._sha
_CONDITIONAL = re.compile(r"如果|假如|除非|仅当|只有|条件|例外|至少|至多|最多|最少|小于|大于|超过|不计|排除|若|按.{0,16}(?:计算|换算)")
_TITLE = re.compile(r"(?m)^(?:[^\r\n]*[｜|]|标题[：:]|主题[：:]|[^\r\n]{1,24}(?:站点|设备|产品|方案|客户|订单|型号)[\r\n])")


def _models():
    return importlib.import_module("runtime.rag.semantic_models")


def policy(model_digest: str, policy_version: str = POLICY_VERSION) -> dict[str, Any]:
    if policy_version != POLICY_VERSION or re.fullmatch(r"[a-f0-9]{64}", model_digest) is None:
        raise ValueError("unsupported explicit scoped atomic policy")
    manifest = _models().verify_model(model_digest)
    from runtime.rag import neural_models

    catalog = neural_models.model_catalog()
    if manifest.get("manifest_digest") != model_digest or not catalog["available"]:
        raise ValueError("locked evaluator/relevance embedding unavailable")
    value = {
        "schema": SCHEMA,
        "version": POLICY_VERSION,
        "policy_revision": POLICY_REVISION,
        "model_digest": model_digest,
        "model_manifest": manifest,
        "relevance_embedding_manifest": catalog["embedding"],
        "thresholds": {"entailment_min": 0.8, "contradiction_max": 0.1, "contradiction_min": 0.5, "semantic_relevance_cosine_min": 0.35},
        "bounds": {
            "max_claims": 8,
            "max_source_premises": 8,
            "max_pairs": MAX_PAIRS,
            "max_structured_claims": 1,
            "max_structured_cited_sources": 1,
            "max_source_characters": 512,
            "max_answer_characters": 2000,
            "max_citations": 3,
        },
        "rules": {
            "mode": "structure-before-scores;header-requires-complete-scope-proof;no-invalid-header-fallback",
            "source_structure": "unique-finite-label-subject-header-immediately-adjacent-single-duration-fact",
            "claim_coverage": "exact-subject-optional-possessive-exact-relation-optional-copula-single-quantity-unit-citations-punctuation",
            "query_coverage": "closed-subject-relation-duration-ask-exact-source-unit-no-condition-or-unit-conversion",
            "inference": "source-fields-only-fixed-S的R是V。-derived-premise-to-complete-semantic-claim",
            "canonical_template": "subject-possessive-relation-copula-source-value-stop-v1",
            "canonical_origins": "every-output-codepoint-source-field-span-or-fixed-policy-grammar;never-answer-values",
            "source_coverage": "complete-record-only-header-single-duration-field-optional-exact-neutral-provenance-note",
            "whole_claim": "all-original-whole-and-atom-candidates-audit-only-in-structured-mode",
            "model_disagreement": "MODEL_RAW_CANONICAL_DISAGREEMENT-audit-not-veto-after-complete-source-and-claim-proof",
            "conflicts": "source-quantity-polarity-subject-conflicts-always-unknown",
            "ordinary": "whole-claim-v2-r2-mode-only-without-title-structure",
            "reference": "independent-complete-record-coverage-canonical-source-support-and-whole-claim-bidirectional-nli",
            "privacy": "formal-hash-only-original-offsets-and-complete-probabilities",
            "unknown": "never-passes",
            "candidate_retention": "no-score-pruning",
            "threshold_preservation": "no-threshold-relaxation",
        },
    }
    return value | {"policy_digest": digest(value)}


def _serialize_record(source, scope):
    """One source-only representation adapter. It receives no answer or scores."""
    text = source["text"]
    hs, ss, fs = scope["source_header_span"], scope["source_subject_span"], scope["source_fact_span"]
    subject = text[ss["start"] : ss["end"]]
    fact = text[fs["start"] : fs["end"]]
    quantity = previous._QUANTITY.pattern.replace(r"\s*", r"[ \t]*")
    field = re.fullmatch(
        rf"(?P<relation>[\u4e00-\u9fff]{{0,10}}(?:等待期|有效期|保留期|保存期|保修期|质保期|期限|时长|周期))"
        rf"(?P<separator>[：:])(?P<value>{quantity})(?P<punct>[。.!！?？]?)(?P<newline>\r\n|\r|\n)?",
        fact,
    )
    if field is None or _sha(field["relation"]) != scope["relation_sha256"]:
        return None
    regions = []

    def region(role, start, end, literal_id=None):
        if start < end:
            row = {"role": role, "start": start, "end": end, "sha256": _sha(text[start:end])}
            if literal_id:
                row["literal_id"] = literal_id
            regions.append(row)

    if text[: hs["start"]].strip():
        return None
    region("boundary-whitespace", 0, hs["start"])
    prefix = text[hs["start"] : ss["start"]]
    if prefix not in {"公开合成资料｜", "公开合成资料|", "标题：", "标题:", "主题：", "主题:"}:
        return None
    region("header-label-syntax", hs["start"], ss["start"])
    region("record-subject", ss["start"], ss["end"])
    if text[ss["end"] : hs["end"]] not in {"\n", "\r", "\r\n"}:
        return None
    region("header-newline-syntax", ss["end"], hs["end"])
    fields = {"subject": {"start": ss["start"], "end": ss["end"], "sha256": _sha(subject)}}
    for name, role in [
        ("relation", "record-relation"),
        ("separator", "field-separator-syntax"),
        ("value", "record-value"),
        ("punct", "field-punctuation-syntax"),
        ("newline", "fact-newline-syntax"),
    ]:
        if field[name]:
            start, end = fs["start"] + field.start(name), fs["start"] + field.end(name)
            region(role, start, end)
            if name in {"relation", "value"}:
                fields[name] = {"start": start, "end": end, "sha256": _sha(text[start:end])}
    cursor = fs["end"]
    for line in text[cursor:].splitlines(keepends=True):
        if not line.strip():
            region("boundary-whitespace", cursor, cursor + len(line))
        elif line.rstrip("\r\n") == "本记录只供本地合成测试，不对应真实组织或服务。":
            region("neutral-provenance-annotation", cursor, cursor + len(line), "local-synthetic-provenance-v1")
        else:
            return None
        cursor += len(line)
    cursor = 0
    for row in regions:
        if row["start"] != cursor:
            return None
        cursor = row["end"]
    if cursor != len(text):
        return None
    fragments = [
        ("source-field", "subject", subject),
        ("fixed-policy-grammar", "possessive", "的"),
        ("source-field", "relation", field["relation"]),
        ("fixed-policy-grammar", "copula", "是"),
        ("source-field", "value", field["value"]),
        ("fixed-policy-grammar", "sentence-stop", "。"),
    ]
    canonical, origins = "", []
    for origin, name, raw in fragments:
        row = {"origin": origin, "output_start": len(canonical), "output_end": len(canonical) + len(raw), "sha256": _sha(raw)}
        if origin == "source-field":
            row.update(field_name=name, source_span=fields[name])
        else:
            row["literal_id"] = name
        origins.append(row)
        canonical += raw
    public = {
        "protocol": "typed-record-canonical-serialization-v1",
        "template_id": "subject-possessive-relation-copula-source-value-stop-v1",
        "derived_not_original_source_span": True,
        "uses_answer_values": False,
        "source_sha256": source["chunk_sha256"],
        "source_full_span": {"start": 0, "end": len(text), "sha256": source["chunk_sha256"]},
        "source_fields": fields,
        "derived_premise_sha256": _sha(canonical),
        "derived_premise_digest": digest(canonical),
        "output_length": len(canonical),
        "origin_segments": origins,
        "source_full_coverage_regions": regions,
        "source_record_digest": digest({"source_sha256": source["chunk_sha256"], "fields": fields}),
    }
    return {"public": public, "canonical": canonical}


def _proof(source, premises, answer, claim, query, citation_ref, occurrence=0, reference=False):
    """Return public hash-only coverage plus private exact pair strings."""
    full = [p for p in premises if p["kind"] == "adjacent-header-duration-fact-v2"]
    if len(full) != 1 or previous._INSTRUCTION.search(source["text"]) or previous._INSTRUCTION.search(answer):
        return None
    header_fact = full[0]
    subject, relation = header_fact["scope_subject"], header_fact["scope_relation"]
    if not subject or not relation or query != query.strip():
        return None
    query_pattern = re.compile(
        rf"(?P<polite>请问)?(?P<subject>{re.escape(subject)})(?P<link>的)?(?P<relation>{re.escape(relation)})"
        r"(?:(?P<count_ask>(?:是|为)?(?:多少|几))(?P<unit>工作日|小时|分钟|个月|天|月|年)|"
        r"(?P<open_ask>(?:是|为)?(?:多久|多长)))(?P<punct>[？?]?)"
    )
    query_match = query_pattern.fullmatch(query)
    if query_match is None:
        return None
    query_regions = []
    for name, role in [
        ("polite", "question-frame"),
        ("subject", "literal-source-scope"),
        ("link", "possessive-syntax"),
        ("relation", "literal-source-relation"),
        ("count_ask", "duration-question-syntax"),
        ("unit", "requested-unit"),
        ("open_ask", "duration-question-syntax"),
        ("punct", "punctuation"),
    ]:
        if query_match[name]:
            query_regions.append(
                {"role": role, "start": query_match.start(name), "end": query_match.end(name), "sha256": _sha(query_match[name])}
            )
    cursor = 0
    for region in query_regions:
        if region["start"] != cursor:
            return None
        cursor = region["end"]
    if cursor != len(query):
        return None
    rows = [m for m in previous._SENTENCE.finditer(answer) if previous._REF.sub("", m.group()).strip() == claim]
    if occurrence >= len(rows):
        return None
    row = rows[occurrence]
    if answer[: row.start()].strip() or answer[row.end() :].strip():
        return None
    raw = row.group()
    # Only harmless boundary whitespace is accounted as syntax; the NLI atom
    # itself must be an exact contiguous answer substring before citations.
    leading = len(raw) - len(raw.lstrip())
    bounded = raw.strip()
    quantity = previous._QUANTITY.pattern.replace(r"\s*", r"[ \t]*")
    citations = r"(?:\[[0-9]+\])+" if not reference else r"(?:\[[0-9]+\])*"
    grammar = re.compile(
        rf"(?P<subject>{re.escape(subject)})(?P<link>的)?"
        rf"(?P<atom>{re.escape(relation)}(?:是|为)?{quantity})"
        rf"(?P<punct_before>[。.!！?？]?)(?P<references>{citations})(?P<punct_after>[。.!！?？]?)"
    )
    matched = grammar.fullmatch(bounded)
    if matched is None:
        return None
    refs = sorted({int(v) for v in previous._REF.findall(matched["references"])})
    if refs and citation_ref not in refs:
        return None
    base = row.start() + leading
    atom_start, atom_end = base + matched.start("atom"), base + matched.end("atom")
    atom = answer[atom_start:atom_end]
    if atom != matched["atom"]:
        return None
    header_raw = header_fact["text"].splitlines(keepends=True)[0]
    fact_start, fact_end = header_fact["start"] + len(header_raw), header_fact["end"]
    fact = source["text"][fact_start:fact_end]
    fact_quantities = previous._quantities(fact)
    if len(fact_quantities) != 1:
        return None
    fact_unit = next(iter(fact_quantities))[1]
    requested_unit = query_match["unit"]
    if requested_unit is not None and requested_unit.replace("个月", "月") != fact_unit:
        return None

    def query_span(name):
        return (
            {"start": query_match.start(name), "end": query_match.end(name), "sha256": _sha(query_match[name])}
            if query_match[name]
            else None
        )

    header = previous._HEADER.fullmatch(header_raw.rstrip("\r\n"))
    if header is None:
        return None
    subject_start = header_fact["start"] + header.start("subject")
    regions = []
    if leading:
        regions.append({"role": "boundary-whitespace", "start": row.start(), "end": base, "sha256": _sha(raw[:leading])})
    for name, role in [
        ("subject", "literal-source-scope"),
        ("link", "possessive-syntax"),
        ("atom", "predicate-nli"),
        ("punct_before", "punctuation"),
        ("references", "citation-syntax"),
        ("punct_after", "punctuation"),
    ]:
        if matched[name]:
            start, end = base + matched.start(name), base + matched.end(name)
            regions.append({"role": role, "start": start, "end": end, "sha256": _sha(answer[start:end])})
    tail = base + len(bounded)
    if tail < row.end():
        regions.append({"role": "boundary-whitespace", "start": tail, "end": row.end(), "sha256": _sha(answer[tail : row.end()])})
    cursor = row.start()
    for region in regions:
        if region["start"] != cursor:
            return None
        cursor = region["end"]
    if cursor != row.end():
        return None
    full_answer_regions = []
    if row.start():
        full_answer_regions.append({"role": "boundary-whitespace", "start": 0, "end": row.start(), "sha256": _sha(answer[: row.start()])})
    full_answer_regions.extend(regions)
    if row.end() < len(answer):
        full_answer_regions.append(
            {"role": "boundary-whitespace", "start": row.end(), "end": len(answer), "sha256": _sha(answer[row.end() :])}
        )
    atom_quantities = previous._quantities(atom)
    answer_unit = next(iter(atom_quantities))[1] if len(atom_quantities) == 1 else None
    public = {
        "protocol": "governed-original-scope-coverage-v1",
        "citation_ref": citation_ref,
        "complete": True,
        "offset_unit": "unicode-codepoints",
        "source_sha256": source["chunk_sha256"],
        "source_header_span": {"start": header_fact["start"], "end": fact_start, "sha256": _sha(header_raw)},
        "source_subject_span": {"start": subject_start, "end": subject_start + len(subject), "sha256": _sha(subject)},
        "source_fact_span": {"start": fact_start, "end": fact_end, "sha256": _sha(fact)},
        "answer_claim_span": {"start": row.start(), "end": row.end(), "sha256": _sha(raw)},
        "answer_atom_span": {"start": atom_start, "end": atom_end, "sha256": _sha(atom)},
        "subject_sha256": _sha(subject),
        "relation_sha256": _sha(relation),
        "coverage_regions": regions,
        "answer_full_span": {"start": 0, "end": len(answer), "sha256": _sha(answer)},
        "answer_outer_whitespace_only": True,
        "answer_full_coverage_regions": full_answer_regions,
        "query_span": {"start": 0, "end": len(query), "sha256": _sha(query)},
        "query_subject_span": query_span("subject"),
        "query_relation_span": query_span("relation"),
        "query_unit_span": query_span("unit"),
        "query_coverage_regions": query_regions,
        "requested_unit_sha256": _sha(requested_unit.replace("个月", "月")) if requested_unit is not None else None,
        "source_unit_sha256": _sha(fact_unit),
        "answer_unit_sha256": _sha(answer_unit) if answer_unit is not None else None,
        "semantic_coverage": "complete-source-field-serialization-and-whole-claim-nli;all-other-regions-explicit-syntax",
        "reference": reference,
    }
    record = _serialize_record(source, public)
    if record is None:
        return None
    public["canonical_serialization"] = record["public"]
    return {"public": public | {"proof_digest": digest(public)}, "fact": fact, "atom": atom, "canonical": record["canonical"]}


def evaluate(answer, citations, query, expected_answer=None, *, model_digest, policy_version=POLICY_VERSION):
    bound = policy(model_digest, policy_version)
    result = {
        "schema": SCHEMA,
        "policy_version": POLICY_VERSION,
        "policy_revision": 1,
        "model_digest": model_digest,
        "policy_digest": bound["policy_digest"],
        "status": "unknown",
        "passed": False,
        "answer_sha256": _sha(answer) if type(answer) is str else None,
        "query_sha256": _sha(query) if type(query) is str else None,
        "reference_sha256": _sha(expected_answer) if type(expected_answer) is str else None,
        "decision_mode": "not_parsed",
        "claims": [],
        "source_premises": [],
        "pair_evidence": [],
        "pair_budget": {"maximum": MAX_PAIRS, "requested": 0, "model_output_complete": False},
        "semantic_reference": {"status": "not_evaluated", "directions": [], "source_evidence": []},
        "scores": {"faithfulness": 0.0, "citation_support": 0.0, "semantic_relevance": None, "semantic_equivalence": None},
        "relevance": {"status": "unknown"},
        "reason_codes": [],
        "audit_flags": [],
    }
    if (
        type(answer) is not str
        or not answer.strip()
        or len(answer) > 2000
        or type(query) is not str
        or not query.strip()
        or len(query) > 4000
        or type(citations) is not list
        or not 1 <= len(citations) <= 3
        or (
            expected_answer is not None and (type(expected_answer) is not str or not expected_answer.strip() or len(expected_answer) > 2000)
        )
    ):
        result["reason_codes"] = ["INPUT_OUTSIDE_BOUNDED_POLICY"]
        return result
    reasons, issues = set(), set()
    try:
        result["relevance"] = previous._relevance(query, answer, bound["relevance_embedding_manifest"])
        result["scores"]["semantic_relevance"] = result["relevance"]["cosine"]
        if result["relevance"]["status"] != "passed":
            reasons.add("QUESTION_RELEVANCE_OR_TARGET_UNSUPPORTED")
    except (ValueError, OSError, TimeoutError):
        reasons.add("QUESTION_RELEVANCE_UNAVAILABLE")
    candidates = []
    for index, source in enumerate(citations, 1):
        if (
            type(source) is not dict
            or type(source.get("text")) is not str
            or not source["text"].strip()
            or len(source["text"]) > 512
            or source.get("chunk_sha256") != _sha(source["text"])
        ):
            result["reason_codes"] = ["SOURCE_HASH_OR_BOUND_INVALID"]
            return result
        rows, errors = previous.source_premises(source, index)
        candidates.append(rows)
        issues.update(errors)
        for row in rows:
            result["source_premises"].append(
                {k: v for k, v in row.items() if k not in {"text", "scope_subject", "scope_relation"}}
                | {
                    "scope_subject_sha256": _sha(row["scope_subject"]) if row["scope_subject"] else None,
                    "scope_relation_sha256": _sha(row["scope_relation"]) if row["scope_relation"] else None,
                }
            )
        if not rows or len(rows) > 8:
            result["reason_codes"] = ["SOURCE_PREMISES_OUTSIDE_BOUND"]
            return result
    structured = any(_TITLE.search(source["text"]) for source in citations)
    result["decision_mode"] = "typed-record-canonical" if structured else "whole-claim-v2-r2"
    claims = previous._claims(answer)
    reference = previous._claims(expected_answer) if expected_answer is not None else []
    if not claims or len(claims) > 8 or (expected_answer is not None and (not reference or len(reference) > 8)):
        result["reason_codes"] = ["CLAIMS_OUTSIDE_BOUND"]
        return result
    all_raw = [p["text"] for rows in candidates for p in rows]
    conflicts = previous._source_conflicts(
        all_raw, previous._relations(query) | previous._relations(answer), previous._entities(query) | previous._entities(answer)
    )
    if conflicts:
        issues.add("SOURCE_CONFLICT_REQUIRES_REVIEW")
    if any(previous._INSTRUCTION.search(c["text"]) for c in citations):
        issues.add("INSTRUCTION_LIKE_SOURCE")
    if any(
        _CONDITIONAL.search(text)
        for text in [query, answer, *(c["text"] for c in citations), *([expected_answer] if expected_answer else [])]
    ):
        issues.add("CONDITIONAL_OR_QUALIFIED_INPUT_UNSUPPORTED")
    requested = re.search(r"(?:多少|几)(工作日|小时|分钟|个月|天|月|年)", query)
    if requested:
        requested_unit = requested[1].replace("个月", "月")
        if requested_unit not in {unit for _, unit in previous._quantities(answer)}:
            issues.add("REQUESTED_UNIT_CONVERSION_UNSUPPORTED")
    reasons.update(issues)
    proofs, reference_proofs = {}, {}
    pairs, pair_kinds = [], {}

    def plan(premise, hypothesis, kind):
        pair = (premise, hypothesis)
        if pair not in pair_kinds:
            pairs.append(pair)
            pair_kinds[pair] = []
        if kind not in pair_kinds[pair]:
            pair_kinds[pair].append(kind)

    used_refs = sorted({ref for _, refs in claims for ref in refs if 1 <= ref <= len(citations)})
    structured_bound = not structured or (
        len(claims) == 1 and len(claims[0][1]) == 1 and len(used_refs) == 1 and (expected_answer is None or len(reference) == 1)
    )
    if not structured_bound:
        reasons.add("STRUCTURED_MULTIPLE_CLAIMS_OR_SOURCES_UNSUPPORTED")
    for i, (claim, refs) in enumerate(claims):
        for ref in refs:
            if not 1 <= ref <= len(citations):
                continue
            for row in candidates[ref - 1]:
                plan(row["text"], claim, "whole-source-claim")
            if structured:
                proof = _proof(citations[ref - 1], candidates[ref - 1], answer, claim, query, ref, sum(c == claim for c, _ in claims[:i]))
                if proof and structured_bound and len(candidates[ref - 1]) + 1 <= 8 and not issues:
                    proofs[(i, ref)] = proof
                    plan(proof["fact"], proof["atom"], "raw-source-predicate-audit")
                    plan(proof["canonical"], claim, "typed-record-to-whole-claim")
                else:
                    reasons.add("STRUCTURED_CLAIM_COVERAGE_INCOMPLETE")
    if expected_answer is not None:
        for i, (claim, _) in enumerate(reference):
            if structured:
                for ref in used_refs:
                    proof = _proof(
                        citations[ref - 1],
                        candidates[ref - 1],
                        expected_answer,
                        claim,
                        query,
                        ref,
                        sum(c == claim for c, _ in reference[:i]),
                        reference=True,
                    )
                    if proof and structured_bound and not issues:
                        reference_proofs[(i, ref)] = proof
                        plan(proof["canonical"], claim, "typed-record-to-reference-claim")
                    else:
                        reasons.add("REFERENCE_COVERAGE_INCOMPLETE")
        for direction, premises, targets in [("reference_to_answer", reference, claims), ("answer_to_reference", claims, reference)]:
            for j, (target, _) in enumerate(targets):
                for i, (premise, _) in enumerate(premises):
                    plan(premise, target, "whole-reference")
                    if structured and used_refs:
                        first = used_refs[0]
                        pp = reference_proofs.get((i, first)) if direction == "reference_to_answer" else proofs.get((i, first))
                        tp = proofs.get((j, first)) if direction == "reference_to_answer" else reference_proofs.get((j, first))
                        if pp and tp:
                            plan(pp["atom"], tp["atom"], "raw-reference-predicate-audit")
    result["pair_budget"]["requested"] = len(pairs)
    scores = {}
    if len(pairs) <= MAX_PAIRS:
        try:
            output = _models().infer_many(pairs, model_digest)
            if len(output) != len(pairs):
                raise ValueError("incomplete pair batch")
            scores = {pair: previous._probabilities(value) for pair, value in zip(pairs, output, strict=True)}
            result["pair_budget"]["model_output_complete"] = True
        except (ValueError, TypeError, OSError, TimeoutError):
            reasons.add("NLI_UNAVAILABLE_OR_PAIR_OUTSIDE_BOUND")
    else:
        reasons.add("PAIR_BUDGET_EXCEEDED")
    pair_ids = {pair: f"pair-{i}" for i, pair in enumerate(pairs, 1)}
    for pair in pairs:
        result["pair_evidence"].append(
            {
                "pair_id": pair_ids[pair],
                "kinds": pair_kinds[pair],
                "premise_sha256": _sha(pair[0]),
                "hypothesis_sha256": _sha(pair[1]),
                "probabilities": scores.get(pair),
                "status": "available" if pair in scores else "unknown",
            }
        )

    def assessed(premise, hypothesis, guards):
        pair = (premise, hypothesis)
        prob = scores.get(pair)
        guards = sorted(set(guards))
        return {
            "pair_id": pair_ids.get(pair),
            "probabilities": prob,
            "guards": guards,
            "verdict": previous._verdict(prob, guards) if prob is not None else "unknown",
        }

    supported = edges_supported = edges = 0
    for i, (claim, refs) in enumerate(claims):
        row = {"claim_id": f"claim-{i + 1}", "claim_sha256": _sha(claim), "citation_refs": refs, "evidence": [], "verdict": "unknown"}
        if not refs or any(not 1 <= ref <= len(citations) for ref in refs):
            reasons.add("CLAIM_CITATION_MISSING_OR_INVALID")
        for ref in refs:
            if not 1 <= ref <= len(citations):
                continue
            edges += 1
            whole = []
            for p in candidates[ref - 1]:
                g = previous._premise_guards(p, query, claim) + list(issues)
                whole.append(
                    {
                        "candidate_id": p["candidate_id"],
                        "source_sentence_sha256": p["text_sha256"],
                        "decision_eligible": not structured,
                        **assessed(p["text"], claim, g),
                    }
                )
            best = max(
                whole,
                key=lambda v: (
                    {"supported": 3, "contradiction": 2, "unsupported": 1, "unknown": 0}[v["verdict"]],
                    (v["probabilities"] or {}).get("entailment", 0),
                ),
            )
            edge = {
                "citation_ref": ref,
                "source_sha256": citations[ref - 1]["chunk_sha256"],
                "decision_mode": result["decision_mode"],
                "whole_claim_candidates": [
                    v
                    | {
                        "selected_for_audit": v is best,
                        "selection_reason": "highest-verdict-entailment-stable-order-audit-only"
                        if v is best
                        else "lower-audit-rank-retained",
                    }
                    for v in whole
                ],
                "whole_claim_verdict": best["verdict"],
                "coverage_proof": None,
                "atomic_candidates": [],
                "decision_candidates": [],
                "audit_flags": [],
            }
            if structured:
                proof = proofs.get((i, ref))
                if proof:
                    atom = assessed(proof["fact"], proof["atom"], previous._guard(proof["fact"], proof["atom"]) + list(issues))
                    edge["atomic_candidates"] = [
                        atom
                        | {"decision_eligible": False, "selected_for_audit": True, "selection_reason": "raw-original-predicate-audit-only"}
                    ]
                    decision = assessed(proof["canonical"], claim, previous._guard(proof["canonical"], claim) + list(issues))
                    edge["decision_candidates"] = [
                        decision
                        | {
                            "selected": True,
                            "selection_reason": "fixed-source-only-canonical-serialization",
                            "derived_premise_sha256": _sha(proof["canonical"]),
                            "not_original_source_span": True,
                        }
                    ]
                    edge["coverage_proof"] = proof["public"]
                    edge["verdict"] = decision["verdict"]
                    if any(v["verdict"] != decision["verdict"] and not v["guards"] for v in [*whole, atom]):
                        edge["audit_flags"].append("MODEL_RAW_CANONICAL_DISAGREEMENT")
                else:
                    edge["verdict"] = "unknown"
            else:
                edge["verdict"] = best["verdict"]
            if issues:
                edge["verdict"] = "unknown"
            if edge["verdict"] == "supported":
                edges_supported += 1
            else:
                reasons.add("CLAIM_NOT_SUPPORTED_UNDER_SELECTED_MODE")
            result["audit_flags"].extend(edge["audit_flags"])
            row["evidence"].append(edge)
        if row["evidence"] and len(row["evidence"]) == len(refs) and all(e["verdict"] == "supported" for e in row["evidence"]):
            row["verdict"] = "supported"
            supported += 1
        result["claims"].append(row)
    semantic_passed = expected_answer is None
    if expected_answer is not None:
        directions = []
        reference_source = []
        if structured:
            for (i, ref), proof in reference_proofs.items():
                claim = reference[i][0]
                decision = assessed(proof["canonical"], claim, previous._guard(proof["canonical"], claim) + list(issues))
                reference_source.append(
                    {
                        "reference_claim_sha256": _sha(claim),
                        "citation_ref": ref,
                        "coverage_proof": proof["public"],
                        "decision_candidate": decision,
                    }
                )
                if decision["verdict"] != "supported":
                    reasons.add("REFERENCE_NOT_SUPPORTED_BY_TYPED_RECORD")

        for name, premises, targets in [("reference_to_answer", reference, claims), ("answer_to_reference", claims, reference)]:
            for j, (target, _) in enumerate(targets):
                matches = []
                for i, (premise, _) in enumerate(premises):
                    full = assessed(premise, target, previous._guard(premise, target))
                    selected = full
                    pp = tp = None
                    if structured and used_refs:
                        first = used_refs[0]
                        pp = reference_proofs.get((i, first)) if name == "reference_to_answer" else proofs.get((i, first))
                        tp = proofs.get((j, first)) if name == "reference_to_answer" else reference_proofs.get((j, first))
                        if not pp or not tp:
                            selected = {
                                "pair_id": None,
                                "probabilities": None,
                                "guards": ["REFERENCE_COVERAGE_INCOMPLETE"],
                                "verdict": "unknown",
                            }
                    atom_audit = assessed(pp["atom"], tp["atom"], previous._guard(pp["atom"], tp["atom"])) if pp and tp else None
                    mismatch = atom_audit is not None and not atom_audit["guards"] and atom_audit["verdict"] != selected["verdict"]
                    if mismatch:
                        result["audit_flags"].append("MODEL_RAW_CANONICAL_DISAGREEMENT")
                    matches.append(
                        {
                            "candidate_id": f"reference-{len(directions) + 1}-{i + 1}",
                            "matched_claim_sha256": _sha(premise),
                            "whole_claim_evidence": full,
                            "atomic_audit_evidence": atom_audit,
                            "audit_flags": ["MODEL_RAW_CANONICAL_DISAGREEMENT"] if mismatch else [],
                            "premise_coverage_proof": pp["public"] if pp else None,
                            "target_coverage_proof": tp["public"] if tp else None,
                            **selected,
                        }
                    )
                best = max(matches, key=lambda v: (v["verdict"] == "supported", (v["probabilities"] or {}).get("entailment", 0)))
                directions.append(
                    {
                        "direction": name,
                        "target_claim_sha256": _sha(target),
                        "verdict": best["verdict"],
                        "candidates": [
                            v | {"selected": v is best, "selection_reason": "mode-fixed-then-supported-entailment-stable-order"}
                            for v in matches
                        ],
                    }
                )
        semantic_passed = (
            all(v["verdict"] == "supported" for v in directions)
            and "REFERENCE_COVERAGE_INCOMPLETE" not in reasons
            and (
                not structured
                or (
                    len(reference_source) == len(reference) * len(used_refs)
                    and all(v["decision_candidate"]["verdict"] == "supported" for v in reference_source)
                )
            )
        )
        result["semantic_reference"] = {
            "status": "passed" if semantic_passed else "unknown",
            "directions": directions,
            "source_evidence": reference_source,
        }
        result["scores"]["semantic_equivalence"] = min(
            (c["probabilities"] or {}).get("entailment", 0) for d in directions for c in d["candidates"] if c["selected"]
        )
        if not semantic_passed:
            reasons.add("REFERENCE_SEMANTICS_NOT_BIDIRECTIONALLY_SUPPORTED")
    result["scores"]["faithfulness"] = supported / len(claims)
    result["scores"]["citation_support"] = edges_supported / edges if edges else 0.0
    passed = supported == len(claims) and edges_supported == edges and semantic_passed and not reasons
    result.update(
        passed=passed,
        status="passed" if passed else "unknown",
        reason_codes=sorted(reasons),
        audit_flags=sorted(set(result["audit_flags"])),
    )
    return result
