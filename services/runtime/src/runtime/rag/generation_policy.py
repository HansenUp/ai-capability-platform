"""Explicit version dispatch, never an environment-driven policy replacement."""

from __future__ import annotations

from typing import Any

from runtime.rag import generation, generation_v2, generation_v3, generation_v4
from runtime.rag.retrieval import (
    GenerationConfig,
    GenerationConfigV2,
    GenerationConfigV3,
    GenerationConfigV4,
    RagConfig,
    RagError,
    RetrievalResult,
)


def module_for(reference: RagConfig):
    config = reference.generation
    if isinstance(config, GenerationConfigV4):
        if config.policy != generation_v4.POLICY:
            raise RagError("RAG_GENERATION_INPUT_INVALID", "unsupported explicit target14B generation policy")
        return generation_v4
    if isinstance(config, GenerationConfigV3):
        if config.policy != generation_v3.POLICY:
            raise RagError("RAG_GENERATION_INPUT_INVALID", "unsupported explicit generation policy")
        return generation_v3
    if isinstance(config, GenerationConfigV2):
        if config.policy != generation_v2.POLICY:
            raise RagError("RAG_GENERATION_INPUT_INVALID", "unsupported explicit generation policy")
        return generation_v2
    if config is None or type(config) is GenerationConfig:
        return generation
    raise RagError("RAG_GENERATION_INPUT_INVALID", "unknown generation reference policy")


def validate_reference(reference: RagConfig) -> dict[str, Any] | None:
    return module_for(reference).validate_reference(reference)


def prompt_parts(result: RetrievalResult, query: str, system_prompt: str = ""):
    return module_for(result.reference).prompt_parts(result, query, system_prompt)


def prompt_for(result: RetrievalResult, query: str, system_prompt: str = "") -> str:
    return module_for(result.reference).prompt_for(result, query, system_prompt)


def schema_for(reference: RagConfig) -> str:
    return module_for(reference).SCHEMA


def is_generated_schema(value: Any) -> bool:
    return type(value) is str and value in {generation.SCHEMA, generation_v2.SCHEMA, generation_v3.SCHEMA, generation_v4.SCHEMA}


def metering_parts(result: RetrievalResult, query: str, system_prompt: str = ""):
    module = module_for(result.reference)
    parts = module.prompt_parts(result, query, system_prompt)
    if module in (generation_v2, generation_v3, generation_v4):
        return parts  # Explicit structured versions already represent one complete ChatML template
    from runtime.rag.generative_model import render_prompt

    raw = "".join(value for _, value in parts)
    rendered = render_prompt(raw)
    if rendered.count(raw) != 1:
        from runtime.context import metering

        raise metering.ContextConfigError("local model prompt framing is invalid")
    before, after = rendered.split(raw, 1)
    return [("framing", before), *parts, ("framing", after)]


async def complete(result: RetrievalResult, query: str, system_prompt: str = "") -> RetrievalResult:
    return await module_for(result.reference).complete(result, query, system_prompt)
