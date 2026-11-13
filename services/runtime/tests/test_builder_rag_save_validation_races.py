"""Real signed HTTP/DB source races; no neural inference or document writes by validate."""
import pytest
from sqlalchemy import update
from test_r2_rag_ingestion import headers, upload
from test_r2_rag_ingestion import setup as setup

from runtime.api import rag_validation
from runtime.rag import generation, ingestion, neural_index, vectors
from runtime.rag.models import RagDocument
from runtime.state import db


@pytest.fixture
def source(setup):
    setup[0].app.include_router(rag_validation.router)
    return setup


def config(document, *, neural=False, vector=False):
    reference = {key: document[key] for key in ('document_id', 'version', 'sha256')} | {'top_k': 3}
    if neural:
        reference['search'] = {'mode': 'hybrid', 'rerank': True, 'vector_index_digest': 'd' * 64,
                               'neural': {'embedding_digest': 'b' * 64, 'reranker_digest': 'c' * 64}}
    elif vector:
        reference['search'] = {'mode': 'hybrid', 'rerank': True, 'vector_index_digest': 'd' * 64}
    return {'config': {'synthetic_rag': reference}}


async def change(document_id, values):
    async with db.SessionLocal() as session:
        await session.execute(update(RagDocument).where(RagDocument.document_id == document_id).values(**values))
        await session.commit()


@pytest.mark.parametrize('refresh,values', [(1, {'active': False}),
                                          (1, {'subjects': [], 'roles': [], 'groups': []}),
                                          (2, {'active': False}),
                                          (2, {'subjects': [], 'roles': [], 'groups': []})])
def test_acl_revoked_inside_initial_or_final_helper_refresh_blocks_save_validation(source, monkeypatch, refresh, values):
    http = source[0]
    doc = upload(source)[0].json()
    original = ingestion.load_verified_document
    calls = []
    async def raced(session, document_id, *args, **kwargs):
        calls.append(document_id)
        if len(calls) == refresh:
            await change(document_id, values)
        return await original(session, document_id, *args, **kwargs)
    monkeypatch.setattr(ingestion, 'load_verified_document', raced)
    reply = http.post('/v1/rag/validate', headers=headers(source), json=config(doc))
    assert reply.status_code == 404, reply.text
    assert 'reference' not in reply.json()
    assert len(calls) == refresh
    assert reply.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('kind', ['neural', 'vector'])
@pytest.mark.parametrize('values,expected', [({'active': False}, 404),
    ({'subjects': [], 'roles': [], 'groups': []}, 404), ({'version': '2'}, 404),
    ({'index_digest': 'f' * 64}, 409), ({'content': 'changed content'}, 409),
    ({'neural_digest': 'e' * 64}, 409), ({'neural_index': {'changed': True}}, 409),
    ({'vector_digest': 'e' * 64}, 409), ({'vector_index': {'changed': True}}, 409),
    ({'filename': 'renamed.txt'}, 409)])
def test_changes_during_awaited_index_check_block_exact_source_adoption(source, monkeypatch, values, expected, kind):
    http = source[0]
    doc = upload(source)[0].json()
    http.portal.call(change, doc['document_id'], {'neural_digest': 'd' * 64, 'neural_index': {'original': True},
                                               'vector_digest': 'd' * 64, 'vector_index': {'original': True}})
    calls = []
    async def checked(session, document, digest, *models):
        calls.append(digest)
        assert digest == 'd' * 64
        await change(document.document_id, values)
        return {'verified': 'test-double-no-model'}
    monkeypatch.setattr(neural_index if kind == 'neural' else vectors, 'verify_for_reference', checked)
    reply = http.post('/v1/rag/validate', headers=headers(source), json=config(doc, neural=kind == 'neural', vector=kind == 'vector'))
    assert reply.status_code == expected, reply.text
    assert 'reference' not in reply.json() and calls == ['d' * 64]


def test_success_preserves_reference_and_returns_after_current_acl_rechecks_without_writes(source, monkeypatch):
    http = source[0]
    doc = upload(source)[0].json()
    before = http.get('/v1/rag/documents/' + doc['document_id'], headers=headers(source)).json()
    calls = []
    original = rag_validation.authorized_document
    async def authorized(*args, **kwargs):
        calls.append(1)
        return await original(*args, **kwargs)
    monkeypatch.setattr(rag_validation, 'authorized_document', authorized)
    def no_generation(reference):
        assert reference.generation is None
    monkeypatch.setattr(generation, 'validate_reference', no_generation)
    body = config(doc)
    reply = http.post('/v1/rag/validate', headers=headers(source), json=body)
    assert reply.status_code == 200, reply.text
    assert reply.json() == {'protocol': 'synthetic-rag-v1', 'reference': body['config']['synthetic_rag']}
    assert calls == [1, 1]
    assert http.get('/v1/rag/documents/' + doc['document_id'], headers=headers(source)).json() == before


def test_stale_plan_source_is_not_enough_after_revocation(source):
    http = source[0]
    doc = upload(source)[0].json()
    selected = config(doc)
    assert http.put('/v1/rag/documents/' + doc['document_id'] + '/access', headers=headers(source),
                    json={'active': False}).status_code == 200
    assert http.post('/v1/rag/validate', headers=headers(source), json=selected).status_code == 404


@pytest.mark.parametrize('values', [{'active': False}, {'neural_index': {'late': True}}, {'version': '2'}])
def test_final_integrity_await_cannot_leave_stale_authorization_row(source, monkeypatch, values):
    http = source[0]
    doc = upload(source)[0].json()
    original = ingestion.load_verified_document
    calls = []
    async def raced(*args, **kwargs):
        result = await original(*args, **kwargs)
        calls.append(1)
        if len(calls) == 2:
            # Actual separate DB commit after helper's last row refresh. Its
            # returned identity object still contains the earlier source/ACL.
            await change(doc['document_id'], values)
        return result
    monkeypatch.setattr(ingestion, 'load_verified_document', raced)
    response = http.post('/v1/rag/validate', headers=headers(source), json=config(doc))
    assert response.status_code == (404 if 'active' in values else 409), response.text
    assert 'reference' not in response.json() and len(calls) == 2


@pytest.mark.parametrize('who', ['bob', 'other-tenant'])
def test_old_pin_never_authorizes_another_human_or_tenant(source, who):
    http = source[0]
    doc = upload(source)[0].json()
    caller = headers(source, 'bob') if who == 'bob' else headers(source, tenant='other-tenant')
    reply = http.post('/v1/rag/validate', headers=caller, json=config(doc))
    assert reply.status_code == 404 and 'reference' not in reply.json()
