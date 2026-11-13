"""Bounded filename selection over real signed, authorized document metadata."""
import pytest
from test_r2_rag_ingestion import headers, upload
from test_r2_rag_ingestion import setup as setup

from runtime.api import builder_rag_candidates as api
from runtime.execution import builder_rag_candidates as candidates


@pytest.fixture
def source(setup):
    setup[0].app.include_router(api.router)
    return setup


def get(source, params=None, caller=None):
    return source[0].get('/v1/builder/rag/candidate-profiles', headers=caller or headers(source), params=params)


def test_unique_filename_selects_authorized_nonlatest_and_no_query_stays_latest(source):
    old = upload(source, filename='earlier-coast.txt')[0].json()
    latest = upload(source, filename='latest-hill.txt')[0].json()
    original = get(source)
    assert original.status_code == 200, original.text
    assert original.json()['document']['document_id'] == latest['document_id']
    explicit = get(source, {'query': '请使用 earlier-coast.txt 的关键词模板。'})
    assert explicit.status_code == 200, explicit.text
    value = explicit.json()
    assert set(value) == set(original.json())
    assert value['document']['document_id'] == old['document_id']
    assert len(value['items']) == 1 and value['items'][0]['profile']['mode'] == 'keyword'
    assert value['items'][0]['profile_ref'] == candidates.profile_ref(value['items'][0]['profile'])
    assert value['unavailable'] == [{'mode': 'neural_generation', 'code': 'RAG_TEMPLATE_UNAVAILABLE'}]
    assert value['complete'] is False and value['selection_is_authorization'] is False
    assert explicit.headers['cache-control'] == 'no-store'
    assert get(source).json() == original.json()


@pytest.mark.parametrize('query', ['not-in-this-catalog.txt', 'EARLIER-COAST.TXT'])
def test_no_literal_match_keeps_latest_partial_observation_without_claiming_requested_file(source, query):
    upload(source, filename='earlier-coast.txt')
    latest = upload(source, filename='latest-hill.txt')[0].json()
    value = get(source, {'query': query}).json()
    assert value['document']['document_id'] == latest['document_id']
    assert value['document']['filename'] == 'latest-hill.txt'
    assert value['complete'] is False


@pytest.mark.parametrize('names,query', [(['same.txt', 'same.txt'], 'same.txt'),
    (['port.txt', 'report.txt'], 'report.txt'), (['coast.txt', 'hill.txt'], 'coast.txt 和 hill.txt')])
def test_duplicate_or_substring_or_multiple_document_match_is_not_arbitrarily_selected(source, monkeypatch, names, query):
    for name in names:
        upload(source, filename=name)
    async def forbidden(*args):
        raise AssertionError('ambiguous source must never prepare any profile')
    monkeypatch.setattr(candidates.factory, 'create', forbidden)
    reply = get(source, {'query': query})
    assert reply.status_code == 409
    assert reply.json()['detail'] == {'code': 'RAG_CANDIDATES_AMBIGUOUS'}
    assert 'items' not in reply.json()


def test_only_five_authorized_documents_are_observed_not_an_unbounded_filename_search(source):
    oldest = upload(source, filename='outside-window.txt')[0].json()
    for index in range(5):
        latest = upload(source, filename=f'inside-window-{index}.txt')[0].json()
    value = get(source, {'query': oldest['filename']}).json()
    assert value['document']['document_id'] == latest['document_id']
    assert value['document']['document_id'] != oldest['document_id'] and value['complete'] is False


@pytest.mark.parametrize('params', [[('query', 'x'), ('query', 'y')], {'query': ''}, {'query': ' '},
                                  {'query': 'x' * 2001}, {'document_id': 'caller-id'}, {'query': 'x', 'actor': 'caller'}])
def test_only_one_bounded_nonblank_original_query_is_accepted(source, params):
    assert get(source, params).status_code == 422


def test_current_authority_filters_filename_candidates_before_selection(source):
    old = upload(source, filename='owner-only.txt')[0].json()
    reply = get(source, {'query': old['filename']}, headers(source, 'bob'))
    assert reply.status_code == 200
    assert reply.json()['document'] is None and reply.json()['items'] == []


def test_selected_nonlatest_document_is_rechecked_after_slow_mode_verification(source, monkeypatch):
    old = upload(source, filename='older-target.txt')[0].json()
    upload(source, filename='latest-other.txt')
    original = candidates.factory.create
    calls = []
    async def raced(session, principal, document_id, version, sha, mode):
        calls.append((document_id, mode))
        if len(calls) == 3:
            from sqlalchemy import update

            from runtime.rag.models import RagDocument
            from runtime.state import db
            async with db.SessionLocal() as second:
                await second.execute(update(RagDocument).where(RagDocument.document_id == old['document_id']).values(active=False))
                await second.commit()
        return await original(session, principal, document_id, version, sha, mode)
    monkeypatch.setattr(candidates.factory, 'create', raced)
    reply = get(source, {'query': old['filename']})
    assert reply.status_code == 404
    assert [item[0] for item in calls] == [old['document_id']] * 3
    assert 'items' not in reply.json()


def test_full_two_thousand_character_query_keeps_nonlatest_filename_at_the_end(source):
    old = upload(source, filename='end-target.txt')[0].json()
    upload(source, filename='newest-other.txt')
    query = 'x' * (2000 - len(old['filename'])) + old['filename']
    assert len(query) == 2000 and old['filename'] not in query[:1000]
    reply = get(source, {'query': query})
    assert reply.status_code == 200, reply.text
    assert reply.json()['document']['document_id'] == old['document_id']
    assert get(source, {'query': query + 'x'}).status_code == 422
