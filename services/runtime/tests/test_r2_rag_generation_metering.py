"""Actual ChatML request estimates preserve source partitions and enforce budgets."""
from __future__ import annotations

import pytest

from runtime.context import metering
from runtime.rag.generation import prompt_parts
from runtime.rag.generative_model import render_prompt
from runtime.rag.retrieval import RagConfig, RetrievalResult, digest
from runtime.state.db import AgentVersion


def test_generation_meter_binds_actual_prompt_and_retrieval_budget():
    from uuid import uuid4

    reference = RagConfig.model_validate({
        "document_id": str(uuid4()), "version": "1", "sha256": "a" * 64,
        "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": "b" * 64,
                   "neural": {"embedding_digest": "c" * 64, "reranker_digest": "d" * 64}},
        "generation": {"model_digest": "e" * 64},
    })
    result = RetrievalResult(reference, digest("保修多久？"), [{"text": "设备保修30个月。"}], "")
    agent = AgentVersion(agent_id="meter", version="1", tenant_id="synthetic", model_alias="mock", config={})
    parts = prompt_parts(result, "保修多久？", "回答简洁。")
    raw = "".join(value for _, value in parts)
    rendered = render_prompt(raw)
    before, after = rendered.split(raw, 1)
    meter = metering.measure_local_generation(agent=agent, parts=[("framing", before), *parts, ("framing", after)])
    assert meter.complete and meter.scope == "local-gguf-chatml-input"
    assert meter.total["serialized_characters"] == len(rendered)
    assert sum(item["serialized_characters"] for item in meter.partitions.values()) == len(rendered)
    assert meter.partitions["retrieval"]["tokens"] > 0
    with pytest.raises(metering.ContextBudgetError):
        metering.enforce({"context_metering": {"limits": {"retrieval": 1}}}, meter)
    changed = metering.measure_local_generation(agent=agent, parts=[("history", rendered + "?")])
    assert changed.request_sha256 != meter.request_sha256
