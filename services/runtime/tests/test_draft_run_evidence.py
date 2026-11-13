"""Read real keyword Run evidence; overflow/tampering fixtures are not model proof."""
from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import select

from runtime.api import rag_documents
from runtime.harness import registry
from runtime.harness.mock import MockHarness
from runtime.state import db
from test_r2_draft_debug import body, debug_client as debug_client, evidence, headers


@pytest.fixture
def setup(debug_client, monkeypatch):
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    debug_client[0].app.include_router(rag_documents.router)
    return debug_client


def start(setup):
    http, provider = setup
    credentials = headers(provider)
    source = http.post("/v1/rag/documents", headers=credentials, json={"request_id": str(uuid4()),
        "filename": "synthetic-evidence.txt", "content": "合成产品：保修期为三年。", "synthetic": True})
    assert source.status_code == 201, source.text
    doc = source.json()
    reference = {"document_id": doc["document_id"], "version": "1", "sha256": doc["sha256"], "top_k": 3}
    request = body(execution_mode="local_real", mock_override=False, text="合成产品保修期？")
    request["snapshot"]["config"] = {"tools": [], "data_class": "public", "synthetic_rag": reference}
    request = body(**request)
    prepared = http.post("/v1/draft-debug/attempts", headers=credentials, json=request)
    assert prepared.status_code == 200, prepared.text
    path = f'/v1/draft-debug/attempts/{prepared.json()["attempt_id"]}'
    response = http.post(path + "/execute", headers=credentials, json=evidence(prepared.json()))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "COMMITTED" and result["result"]["run_state"] == "completed", result
    return path, result, reference, credentials


async def rows_for(run_id):
    async with db.SessionLocal() as session:
        return list((await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run_id,
            db.RunEventRow.type == "rag.retrieved").order_by(db.RunEventRow.seq))).all())


def test_original_persisted_payload_and_snapshot_reference_are_read_without_writes(setup, client):
    http, _ = setup
    path, attempt, reference, credentials = start(setup)
    records = client.portal.call(rows_for, attempt["result"]["run_id"])
    assert records, "actual runner must have persisted RAG evidence"
    expected = [{"seq": row.seq, "type": row.type, "payload": row.payload, "ts": row.ts.isoformat()} for row in records]
    response = http.get(path + "/run-evidence", headers=credentials)
    assert response.status_code == 200, response.text
    value = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert value["protocol"] == "isolated-draft-run-evidence-v1"
    assert value["attempt_id"] == attempt["attempt_id"] and value["debug_id"] == attempt["debug_id"]
    assert value["snapshot_digest"] == attempt["snapshot_digest"]
    assert value["run_id"] == attempt["result"]["run_id"] and value["run_state"] == "completed"
    assert value["rag_reference"] == reference and value["complete"] is True
    assert value["items"] == expected
    assert "只读调试" not in response.text and '"run.created"' not in response.text
    after = client.portal.call(rows_for, attempt["result"]["run_id"])
    assert len(after) == len(records)


def test_current_source_revocation_hides_content_but_inspect_and_ack_remain(setup):
    http, _ = setup
    path, attempt, reference, credentials = start(setup)
    revoked = http.put(f'/v1/rag/documents/{reference["document_id"]}/access', headers=credentials, json={"active": False})
    assert revoked.status_code == 200
    response = http.get(path + "/run-evidence", headers=credentials)
    assert response.status_code == 403 and response.headers["cache-control"] == "no-store"
    assert "三年" not in response.text and "items" not in response.json()
    metadata = http.get(path, headers=credentials)
    assert metadata.status_code == 200 and metadata.json()["result"]["content_available"] is False
    acknowledged = http.post(path + "/acknowledge", headers=credentials, json=evidence(metadata.json()))
    assert acknowledged.status_code == 200 and acknowledged.json()["acknowledged"] is True


def test_other_identity_query_injection_and_mock_run_are_denied(setup):
    http, provider = setup
    path, _, _, credentials = start(setup)
    for other in (headers(provider, subject="bob"), headers(provider, tenant="other")):
        assert http.get(path + "/run-evidence", headers=other).status_code == 404
    assert http.get(path + "/run-evidence?run_id=foreign", headers=credentials).status_code == 422
    assert http.get(path + "/run-evidence").status_code == 401
    current = http.get(path, headers=credentials).json()
    assert http.post(path + "/acknowledge", headers=credentials, json=evidence(current)).status_code == 200
    mock = http.post("/v1/draft-debug/attempts", headers=credentials, json=body()).json()
    response = http.get(f'/v1/draft-debug/attempts/{mock["attempt_id"]}/run-evidence', headers=credentials)
    assert response.status_code == 409 and "items" not in response.json()


@pytest.mark.anyio
async def test_same_owner_foreign_attempt_run_pointer_is_not_accepted(setup):
    http, _ = setup
    first_path, first, _, credentials = start(setup)
    assert http.post(first_path + "/acknowledge", headers=credentials, json=evidence(first)).status_code == 200
    _, second, _, _ = start(setup)
    async with db.SessionLocal() as session:
        row = await session.get(db.DebugAttempt, first["attempt_id"])
        row.result = {**row.result, "run_id": second["result"]["run_id"]}
        await session.commit()
    response = http.get(first_path + "/run-evidence", headers=credentials)
    assert response.status_code == 409 and "items" not in response.json()


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["overflow", "oversized", "wrong_source", "raw_prompt", "working"])
async def test_persisted_limits_and_invalid_payload_never_claim_complete(setup, kind):
    http, _ = setup
    path, attempt, _, credentials = start(setup)
    run_id = attempt["result"]["run_id"]
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        row = await session.scalar(select(db.RunEventRow).where(db.RunEventRow.run_id == run_id, db.RunEventRow.type == "rag.retrieved"))
        if kind == "overflow":
            # Explicit synthetic overflow records only test bounded reads.
            for index in range(11):
                session.add(db.RunEventRow(run_id=run_id, seq=run.last_seq + index + 1, type="rag.retrieved", payload=deepcopy(row.payload)))
            # Do not trust a stale Run projection to hide persisted extra rows
            # and falsely mark this bounded evidence list complete.
        elif kind == "oversized":
            row.payload = {**row.payload, "test_padding": "x" * (128 * 1024)}
        elif kind == "wrong_source":
            row.payload = {**row.payload, "document_id": str(uuid4())}
        elif kind == "raw_prompt":
            row.payload = {**row.payload, "generation": {"raw_prompt": "must-never-leak"}}
        else:
            run.state = "working"
        await session.commit()
    response = http.get(path + "/run-evidence", headers=credentials)
    if kind in {"wrong_source", "raw_prompt"}:
        assert response.status_code == 409 and "must-never-leak" not in response.text
    else:
        assert response.status_code == 200, response.text
        assert response.json()["complete"] is False
        assert len(response.json()["items"]) <= 10
        assert len(response.content) <= 128 * 1024
        if kind == "oversized":
            assert response.json()["items"] == []
