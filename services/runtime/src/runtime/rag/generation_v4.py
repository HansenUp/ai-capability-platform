"""Explicit target 14B RAG generation v4; no change to v1, source authorization or NLI.

One native JSON answer field is projected verbatim. No truncation, repetition
removal, citation addition, best-of retry or fallback answer is performed.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any

from runtime.rag import generation as legacy
from runtime.rag import generative_model14_v4 as backend
from runtime.rag.retrieval import RagConfig, RagError, RetrievalResult, digest

POLICY = backend.POLICY
PROMPT_VERSION = "bounded-cited-role-separated-chat-14b-v4"
TEMPLATE_VERSION = backend.TEMPLATE_VERSION
SCHEMA = "local-generative-rag-v7"
ALGORITHM = "pretrained-hybrid-neural-rerank-local-generation-14b-v4"
_CITATION = re.compile(r"\[([0-9]+)\]")


def validate_reference(reference: RagConfig) -> dict[str, Any] | None:
    if reference.generation is None:
        return None
    if getattr(reference.generation, "policy", None) != POLICY:
        raise RagError("RAG_GENERATION_INPUT_INVALID", "explicit target14B generation v4 reference required; no policy fallback")
    import os

    if os.environ.get("RUNTIME_RAG_GENERATIVE") != "1":
        raise RagError("RAG_GENERATION_UNAVAILABLE", "explicit local target14B profile required")
    try:
        manifest = backend.verify_model(reference.generation.model_digest)
        if reference.generation.evaluation is not None:
            if os.environ.get("RUNTIME_RAG_FAITHFULNESS") != "1":
                raise RagError("RAG_EVALUATION_UNAVAILABLE", "explicit evaluation profile required")
            from runtime.rag.semantic_models import verify_model

            verify_model(reference.generation.evaluation.model_digest)
        return manifest
    except (ValueError, OSError) as exc:
        if isinstance(exc, RagError):
            raise
        raise RagError("RAG_GENERATION_UNAVAILABLE", "explicit target14B model/evaluator unavailable; no fallback") from exc


def source_binding(result: RetrievalResult) -> str:
    reference = result.reference.model_dump(mode="json")
    if result.reference.generation is not None:
        reference["generation"] = result.reference.generation.model_dump(mode="json")
    return backend.sha256(backend.canonical({"reference": reference, "query_sha256": result.query_sha256, "citations": result.citations}))


def prompt_parts(result: RetrievalResult, query: str, system_prompt: str = "") -> list[tuple[str, str]]:
    """Joining exact logical partitions yields the full one-template ChatML input."""
    backend.checked_text(query)
    backend.checked_text(system_prompt)
    sources = []
    for number, citation in enumerate(result.citations, 1):
        if type(citation) is not dict or type(citation.get("text")) is not str:
            raise RagError("RAG_GENERATION_INPUT_INVALID", "retrieved source text unavailable")
        backend.checked_text(citation["text"])
        sources.append({"id": number, "text": citation["text"]})
    persona = "\nAgent人设：" + system_prompt if system_prompt else ""

    def dump(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    return [
        ("framing", "<|im_start|>system\n"),
        ("system", backend.SYSTEM_INSTRUCTIONS + persona),
        ("framing", '<|im_end|>\n<|im_start|>user\n{"sources":'),
        ("retrieval", dump(sources)),
        ("framing", ',"question":'),
        ("history", dump(query)),
        ("framing", "}<|im_end|>\n<|im_start|>assistant\n"),
    ]


def prompt_for(result: RetrievalResult, query: str, system_prompt: str = "") -> str:
    value = "".join(text for _, text in prompt_parts(result, query, system_prompt))
    return backend.validate_prompt(value)


def citation_refs(text: str, count: int) -> list[int]:
    return legacy.citation_refs(text, count)


async def complete(result: RetrievalResult, query: str, system_prompt: str = "") -> RetrievalResult:
    manifest = validate_reference(result.reference)
    if manifest is None:
        return result
    assert result.reference.generation is not None
    if result.query_sha256 != digest(query):
        raise RagError("RAG_GENERATION_INPUT_INVALID", "generation query differs from authorized retrieval")
    if type(system_prompt) is not str or len(system_prompt) > 4000:
        raise RagError("RAG_GENERATION_INPUT_INVALID", "bounded plain Agent persona required")
    prompt = prompt_for(result, query, system_prompt)
    binding = source_binding(result)
    output = None
    if result.citations:
        try:
            output = await backend.generate_async(
                prompt, result.reference.generation.model_digest, source_count=len(result.citations), source_binding_sha256=binding
            )
        except (ValueError, OSError, TimeoutError) as exc:
            raise RagError("RAG_GENERATION_FAILED", "local target14B v4 generation failed; no fallback answer") from exc
        private_raw = output.pop("_native_stdout", None)
        if private_raw is not None and (type(private_raw) is not str or digest(private_raw) != output.get("stdout_sha256")):
            raise RagError("RAG_GENERATION_OUTPUT_INVALID", "private native provenance differs")
        try:
            answer = output.get("text")
            if type(answer) is not str or not answer.strip() or len(answer) > backend.MAX_ANSWER_CHARACTERS:
                raise RagError("RAG_GENERATION_OUTPUT_INVALID", "bounded nonempty native answer required")
            if output.get("finish_reason") != "eos":
                raise RagError("RAG_GENERATION_INCOMPLETE", "native generation incomplete")
            refs = citation_refs(answer, len(result.citations))
            if not re.search(r"[a-zA-Z0-9\u4e00-\u9fff]", _CITATION.sub("", answer)):
                raise RagError("RAG_GENERATION_OUTPUT_INVALID", "native answer contains no answer text")
            if (
                output.get("generation_contract") != POLICY
                or output.get("template_version") != TEMPLATE_VERSION
                or output.get("model_manifest_digest") != manifest["manifest_digest"]
                or output.get("prompt_sha256") != digest(prompt)
                or output.get("answer_sha256") != digest(answer)
                or output.get("source_binding_sha256") != binding
                or output.get("fresh_inference") is not True
                or output.get("postprocessing_repair") is not False
            ):
                raise RagError("RAG_GENERATION_OUTPUT_INVALID", "native target14B v4 evidence binding differs")
            hash_fields = (
                "stdout_sha256",
                "raw_output_sha256",
                "native_json_sha256",
                "schema_sha256",
                "sampling_schema_sha256",
                "validation_schema_sha256",
            )
            if (
                any(type(output.get(key)) is not str or re.fullmatch("[a-f0-9]{64}", output[key]) is None for key in hash_fields)
                or output["raw_output_sha256"] != output["stdout_sha256"]
                or output["schema_sha256"] != digest(backend.sampling_grammar(len(result.citations)))
                or output["sampling_schema_sha256"] != output["schema_sha256"]
                or output["validation_schema_sha256"] != digest(backend.canonical(backend.validation_schema(len(result.citations))))
                or output.get("sampling_adaptation_policy") != backend.SAMPLING_ADAPTATION_POLICY
                or output.get("sampling_format") != "gbnf-v1"
                or output.get("sampling_grammar_sha256") != output["schema_sha256"]
                or output.get("citation_contract_sha256") != digest(backend.canonical(backend.citation_contract(len(result.citations))))
                or type(output.get("source_count")) is not int
                or output["source_count"] != len(result.citations)
                or output.get("allowed_citation_refs") != list(range(1, len(result.citations) + 1))
                or any(type(n) is not int for n in output["allowed_citation_refs"])
                or output.get("native_schema_sampling") is not True
                or type(output.get("transport_end_marker_removed")) is not bool
                or output.get("protocol_projection") != "strict-single-json-answer-field-14b-v4"
                or (output.get("termination_evidence"), output.get("transport_end_marker_removed"))
                not in {("cli-eog-stdout-v4", True), ("cli-eog-stderr-v4", False)}
            ):
                raise RagError("RAG_GENERATION_OUTPUT_INVALID", "native target14B v4 schema or output provenance differs")
            for key in ("input_tokens", "output_tokens", "preflight_input_tokens"):
                if type(output.get(key)) is not int or output[key] <= 0:
                    raise RagError("RAG_GENERATION_OUTPUT_INVALID", "native usage invalid")
            if (
                output["input_tokens"] + backend.MAX_OUTPUT_TOKENS >= backend.CONTEXT_TOKENS
                or output["preflight_input_tokens"] + backend.MAX_OUTPUT_TOKENS >= backend.CONTEXT_TOKENS
                or output["output_tokens"] >= backend.MAX_OUTPUT_TOKENS
            ):
                raise RagError("RAG_GENERATION_OUTPUT_INVALID", "native target14B v4 budget evidence differs")
        except (RagError, ValueError, TypeError, KeyError):
            if type(private_raw) is str:
                backend.capture_rejected_native(
                    private_raw,
                    {
                        "model_manifest_digest": result.reference.generation.model_digest,
                        "prompt_sha256": digest(prompt),
                        "schema_sha256": output.get("schema_sha256"),
                        "input_digest": binding,
                        "input_tokens": output.get("input_tokens"),
                        "output_tokens": output.get("output_tokens"),
                    },
                )
            raise
    else:
        answer, refs = result.answer, []
    evidence_fields = (
        "stdout_sha256",
        "raw_output_sha256",
        "native_json_sha256",
        "schema_sha256",
        "sampling_schema_sha256",
        "validation_schema_sha256",
        "sampling_adaptation_policy",
        "sampling_format",
        "sampling_grammar_sha256",
        "citation_contract_sha256",
        "source_count",
        "allowed_citation_refs",
        "transport_end_marker_removed",
        "protocol_projection",
        "native_schema_sampling",
        "fresh_inference",
        "preflight_input_tokens",
        "termination_evidence",
    )
    generation = {
        "model_manifest": manifest,
        "model_digest": result.reference.generation.model_digest,
        "policy": POLICY,
        "generation_contract": POLICY,
        "prompt_version": PROMPT_VERSION,
        "template_version": TEMPLATE_VERSION,
        "prompt_sha256": digest(prompt),
        "source_binding_sha256": binding,
        "status": "generated" if output else "no_match",
        "input_tokens": output["input_tokens"] if output else 0,
        "output_tokens": output["output_tokens"] if output else 0,
        "finish_reason": output["finish_reason"] if output else "no_match",
        "answer_sha256": digest(answer),
        "citation_refs": refs,
        "citation_policy": "retrieved-number-membership-v1-not-semantic-faithfulness",
        "postprocessing_repair": False,
        **({key: output[key] for key in evidence_fields} if output else {}),
    }
    if result.reference.generation.evaluation is not None:
        generation["evaluation"] = result.reference.generation.evaluation.model_dump(mode="json")
    pipeline = dict(result.pipeline or {}) | {"schema": SCHEMA, "algorithm": ALGORITHM, "generation": generation}
    return replace(result, answer=answer, pipeline=pipeline)
