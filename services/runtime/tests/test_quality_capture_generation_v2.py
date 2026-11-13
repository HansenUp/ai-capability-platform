"""Capture/dataset revalidation must read the original v2 Run, not regenerate.

This targets orchestration with real SQLite events and a bounded validation
adapter. Native provenance validation itself is covered by quality-v2 tests.
"""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from test_r2_rag_generation import reference

from runtime.api import quality_capture as api
from runtime.api.auth import Principal
from runtime.rag import generation_v2, generation_v3, generation_v4
from runtime.state import db


@pytest.mark.parametrize("generation", [generation_v2, generation_v3, generation_v4])
@pytest.mark.parametrize("mismatch", [False, True])
async def test_capture_revalidation_uses_original_events_and_no_second_generation(monkeypatch, mismatch, generation):
    principal = Principal(tenant_id="capture-v2", subject="human:alice", auth_method="user", token="unit-" + uuid4().hex)
    config = reference()
    config["generation"]["policy"] = generation.POLICY
    agent = SimpleNamespace(config={"synthetic_rag": config})
    run_id = "run_" + uuid4().hex[:20]
    original = {"schema": generation.SCHEMA, "answer_sha256": "a"*64}
    row = SimpleNamespace(source_binding={"rag_evidence": original}, source_run_id=run_id,
        tenant_id=principal.tenant_id, subject=principal.subject, input="Synthetic bounded query")
    seen = []
    async def authorize(*_args):
        return agent
    async def validate(_session, actual_agent, actual_principal, query, events):
        assert actual_agent is agent and actual_principal is principal and query == row.input
        assert [event.seq for event in events] == [1, 2]
        assert events[1].payload["text"] == "Original model output"
        seen.append("original-events-validated")
        return deepcopy(original) if not mismatch else {**original, "answer_sha256": "b"*64}
    async def forbidden(*_args, **_kwargs):
        pytest.fail("Capture/dataset reads must not generate a replacement answer")
    monkeypatch.setattr(api.common, "authorize_run_agent", authorize)
    monkeypatch.setattr(api.rag_quality, "validate_run", validate)
    monkeypatch.setattr(api.rag_quality, "expected", forbidden)
    monkeypatch.setattr(generation.backend, "generate_async", forbidden)
    async with db.SessionLocal() as session:
        session.add(db.Run(run_id=run_id, tenant_id=principal.tenant_id, subject=principal.subject,
            agent_id="capture-v2", agent_version="1", model_alias="default-chat", state="completed", last_seq=2))
        session.add_all([db.RunEventRow(run_id=run_id, seq=1, type="rag.retrieved", payload={}),
            db.RunEventRow(run_id=run_id, seq=2, type="model.response", payload={"text":"Original model output"})])
        await session.commit()
        if mismatch:
            with pytest.raises(HTTPException) as error:
                await api.current_rag_capture(session, row, principal)
            assert error.value.status_code == 409
        else:
            await api.current_rag_capture(session, row, principal)
    assert seen == ["original-events-validated"]
