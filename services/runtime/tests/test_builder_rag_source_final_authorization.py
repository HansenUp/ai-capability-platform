"""Signed search races against real second-connection commits; no model inference."""
import pytest
from sqlalchemy import update
from test_r2_rag_ingestion import headers, upload
from test_r2_rag_ingestion import setup as setup

from runtime.api import rag_validation
from runtime.rag import ingestion
from runtime.rag.models import RagDocument
from runtime.state import db


@pytest.fixture
def source(setup):
    setup[0].app.include_router(rag_validation.router)
    return setup


async def change(document_id, values):
    async with db.SessionLocal() as second:
        await second.execute(update(RagDocument).where(RagDocument.document_id == document_id).values(**values))
        await second.commit()


def search(http, source, document, caller=None):
    reference = {key: document[key] for key in ("document_id", "version", "sha256")}
    return http.post('/v1/rag/search', headers=caller or headers(source), json={
        'config': {'synthetic_rag': {**reference, 'top_k': 3}}, 'query': '保修期是多少？'})


@pytest.mark.parametrize('phase', [1, 2])
@pytest.mark.parametrize('values,expected', [({'active': False}, 404),
    ({'subjects': [], 'roles': [], 'groups': []}, 404), ({'tenant_id': 'other-tenant'}, 404),
    ({'version': '2'}, 409), ({'content': 'changed source bytes'}, 409),
    ({'index_digest': 'e' * 64}, 409), ({'vector_index': {'late': True}}, 409),
    ({'neural_index': {'late': True}}, 409), ({'neural_digest': 'f' * 64}, 409)])
def test_initial_and_final_search_verification_cannot_return_stale_source(source, monkeypatch, phase, values, expected):
    http = source[0]
    doc = upload(source)[0].json()
    original = ingestion.load_verified_document
    calls = []
    async def raced(session, document_id, *args, **kwargs):
        result = await original(session, document_id, *args, **kwargs)
        calls.append(document_id)
        if len(calls) == phase:
            # This is a real independent committed SQL update while the old
            # identity row remains stale. Only verifier work is wrapped.
            await change(document_id, values)
        return result
    monkeypatch.setattr(ingestion, 'load_verified_document', raced)
    reply = search(http, source, doc)
    assert reply.status_code == expected, reply.text
    assert len(calls) == phase
    assert 'citations' not in reply.json() and 'answer' not in reply.json()
    assert reply.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('caller', ['bob', 'other-tenant'])
def test_previous_reference_never_becomes_another_identitys_source(source, caller):
    doc = upload(source)[0].json()
    identity = headers(source, 'bob') if caller == 'bob' else headers(source, tenant='other-tenant')
    reply = search(source[0], source, doc, identity)
    assert reply.status_code == 404
    assert 'citations' not in reply.json() and 'answer' not in reply.json()


def test_successful_search_preserves_source_and_index_building_contract_without_writes(source):
    http = source[0]
    doc = upload(source)[0].json()
    path = '/v1/rag/documents/' + doc['document_id']
    before = http.get(path, headers=headers(source)).json()
    reply = search(http, source, doc)
    assert reply.status_code == 200, reply.text
    assert reply.json()['citations'] and reply.json()['answer']
    assert http.get(path, headers=headers(source)).json() == before
    # Public explicit vector backfill still returns the ordinary metadata contract;
    # it does not acquire a different row type or authority from a read snapshot.
    index = http.post(path + '/vector-index', headers=headers(source))
    assert index.status_code == 200, index.text
    assert index.json()['document_id'] == doc['document_id']


def test_integrity_only_primitive_does_not_silently_become_an_authorization_api(source):
    doc = upload(source)[0].json()
    source[0].portal.call(change, doc['document_id'], {'active': False})
    async def inspect():
        async with db.SessionLocal() as session:
            row, chunks = await ingestion.load_verified_document(session, doc['document_id'], doc['version'], doc['sha256'])
            assert row.active is False and chunks
    source[0].portal.call(inspect)
    assert search(source[0], source, doc).status_code == 404
