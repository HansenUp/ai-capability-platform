"""Explicit human command assembly; Runtime catalogs mocked, no model/save dispatch."""
import json
from functools import partial

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from test_builder_rag_candidates import setup as candidate_setup

from console_api import builder_explicit_plans as plans
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest
from console_api.builder_explicit_commands import ExplicitCommandError, parse_command


def setup(c, monkeypatch):
    h, sid, _, _, raw = candidate_setup(c, monkeypatch)
    op = Operator('alice', h['X-Console-Tenant'], Role.ADMIN)
    async def identity(token, who):
        if token != h['X-AI-User-Token'] or (who.user, who.tenant) != ('alice', op.tenant):
            raise HTTPException(403, 'current human mismatch')
    monkeypatch.setattr(plans, '_identity', identity)
    calls = []
    def remote(request):
        calls.append(request.url.path)
        assert request.method == 'GET'
        assert request.url.params['query'] == 'public-exhibit.txt'
        return httpx.Response(200, json=raw)
    monkeypatch.setattr(plans.builder_rag_candidates, '_transport', httpx.MockTransport(remote))
    async def basis():
        async with plans.db.SessionLocal() as s:
            row = await plans.builder_sessions.owned_session(s, sid, op)
            actual = await plans.builder_sessions.target_baseline(s, op, row.agent_id, row.version)
            pending = await plans.builder_sessions.owned_action(s, sid, row.pending_action_id, op) if row.pending_action_id else None
            four = pending.payload['call']['arguments'] if pending else (
                {key: actual[key] for key in ('system_prompt', 'model_alias', 'harness', 'config')} if actual else None)
            return four, {'source_kind': 'pending_proposal' if pending else 'agent_baseline' if actual else 'new_draft',
                'agent_baseline_is_none': actual is None, 'agent_baseline_digest': payload_digest(actual),
                'pending_action_id': pending.id if pending else None, 'pending_action_digest': pending.payload_digest if pending else None}
    def run(text, *, metadata=None, baseline=None, who=None, query=''):
        current, source = c.portal.call(basis)
        request = Request({'type': 'http', 'method': 'POST', 'path': '/builder/conversation',
            'headers': [(key.lower().encode(), value.encode()) for key, value in h.items()], 'query_string': query.encode()})
        return c.portal.call(partial(plans.compile_explicit, parse_command(text), sid, request, who or op,
                                     current if baseline is None else baseline, source if metadata is None else metadata))
    return h, sid, run, calls, raw, basis


def pending(c, h, sid):
    draft = {'system_prompt': 'unadopted', 'model_alias': 'default-chat', 'harness': None,
             'config': {'tools': [], 'opaque': {'retain': True, 'count': 0, 'nullable': None, 'array': [1, 2]}}}
    reply = c.post('/builder/sessions/' + sid + '/proposals', headers=h,
                   json={'request_id': 'unconfirmed', 'expected_revision': 0, 'draft': draft})
    assert reply.status_code == 201, reply.text
    return draft


def assert_non_model(evidence):
    assert evidence['protocol'] == 'builder-explicit-user-command-v1'
    assert evidence['origin'] == 'explicit_user_command'
    assert evidence['model_call_scope'] == 'planning_llm' and evidence['planning_model_called'] is False
    assert evidence['source_verification_may_run_neural_models'] == (evidence['command_kind'] == 'create_rag')
    for field in ('fresh_inference', 'native_model_called', 'native_schema_sampling', 'postprocessing_repair', 'executes_actions'):
        assert evidence[field] is False
    assert not {'model_intent', 'model_operations', 'raw_output', 'model_manifest_digest'} & evidence.keys()


def test_set_exact_persona_and_merge_pending_preserve_original_without_saving(c, monkeypatch):
    h, sid, run, calls, _, _ = setup(c, monkeypatch)
    original = pending(c, h, sid)
    before = c.get('/builder/sessions/' + sid, headers=h).json()
    result, evidence = run('/set system_prompt ' + json.dumps('Literal persona Y：保留编号。', ensure_ascii=False))
    assert result.system_prompt == 'Literal persona Y：保留编号。'
    assert result.config == original['config'] and result.harness is None
    assert_non_model(evidence)
    assert evidence['draft_digest'] == payload_digest(result.model_dump(mode='json'))
    assert 'Literal persona' not in json.dumps(evidence)
    merged, _ = run('/merge config {"opaque":{"nullable":null,"array":[false]},"extra":{}}')
    assert merged.config['opaque'] == {'retain': True, 'count': 0, 'nullable': None, 'array': [False]}
    assert merged.config['extra'] == {}
    assert c.get('/builder/sessions/' + sid, headers=h).json() == before
    assert c.get('/agents', headers=h).json() == [] and calls == []


@pytest.mark.parametrize('mode', ['keyword', 'neural_generation'])
def test_create_rag_requires_exact_verified_filename_and_mode_without_persisting(c, monkeypatch, mode):
    h, sid, run, calls, raw, _ = setup(c, monkeypatch)
    before = c.get('/builder/sessions/' + sid, headers=h).json()
    result, evidence = run('/create rag "public-exhibit.txt" ' + mode)
    profile = next(item for item in raw['items'] if item['profile']['mode'] == mode)
    assert result.system_prompt == ''
    assert {key: getattr(result, key) for key in ('model_alias', 'harness', 'config')} == {
        key: profile['profile'][key] for key in ('model_alias', 'harness', 'config')}
    assert evidence['selected_profile_ref'] == profile['profile_ref'] and evidence['selected_mode'] == mode
    assert_non_model(evidence)
    assert calls == ['/v1/builder/rag/candidate-profiles']
    assert c.get('/builder/sessions/' + sid, headers=h).json() == before
    assert c.get('/agents', headers=h).json() == []


def test_no_exact_filename_never_uses_latest_fallback(c, monkeypatch):
    _, _, run, _, raw, _ = setup(c, monkeypatch)
    monkeypatch.setattr(plans.builder_rag_candidates, '_transport', httpx.MockTransport(lambda r: httpx.Response(200, json=raw)))
    with pytest.raises(plans.TemplateUnavailable) as exc:
        run('/create rag "unlisted.txt" neural_generation')
    assert exc.value.code == 'BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE' and 'unlisted' not in str(exc.value)


def test_missing_neural_mode_never_downgrades_to_keyword(c, monkeypatch):
    _, _, run, _, raw, _ = setup(c, monkeypatch)
    raw['items'] = [item for item in raw['items'] if item['profile']['mode'] == 'keyword']
    raw['unavailable'] = [{'mode': 'neural_generation', 'code': 'RAG_TEMPLATE_UNAVAILABLE'}]
    with pytest.raises(plans.TemplateUnavailable):
        run('/create rag "public-exhibit.txt" neural_generation')


def model_source(h, monkeypatch, *, available=True):
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(plans.builder_model_profiles, '_identity', identity)
    value = {'protocol': 'builder-model-profiles-v1', 'tenant_id': h['X-Console-Tenant'], 'subject': 'human:alice',
             'available': available, 'metadata': {'model_id': 'local', 'revision': 'b' * 40, 'manifest_digest': 'a' * 64},
             'profiles': [{'profile_id': 'local-standalone-generation-v1', 'model_alias': 'local-qwen', 'harness': 'mock',
                           'config': {'tools': [], 'data_class': 'public', 'local_generation': {
                               'policy': 'locked-local-chat-v1', 'model_digest': 'a' * 64}}}] if available else []}
    monkeypatch.setattr(plans.builder_model_profiles, '_transport', httpx.MockTransport(lambda r: httpx.Response(200, json=value)))


def test_create_model_uses_verified_profile_and_empty_persona_without_saving(c, monkeypatch):
    h, _, run, calls, _, _ = setup(c, monkeypatch)
    model_source(h, monkeypatch)
    result, evidence = run('/create model local-standalone-generation-v1')
    assert result.system_prompt == '' and result.model_alias == 'local-qwen'
    assert result.config['local_generation']['model_digest'] == 'a' * 64
    assert evidence['selected_profile_id'] == 'local-standalone-generation-v1'
    assert_non_model(evidence)
    assert calls == [] and c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('available,profile_id', [(False, 'local-standalone-generation-v1'), (True, 'unknown-profile')])
def test_unavailable_or_unknown_model_has_fixed_no_fallback_failure(c, monkeypatch, available, profile_id):
    h, _, run, _, _, _ = setup(c, monkeypatch)
    model_source(h, monkeypatch, available=available)
    with pytest.raises(plans.TemplateUnavailable):
        run('/create model ' + profile_id)


def test_create_cannot_retarget_existing_or_pending_configuration(c, monkeypatch):
    h, sid, run, calls, _, _ = setup(c, monkeypatch)
    pending(c, h, sid)
    with pytest.raises(plans.TemplateUnavailable):
        run('/create rag "public-exhibit.txt" neural_generation')
    assert calls == []


@pytest.mark.parametrize('change', ['source_digest', 'pending_draft', 'pending_action_digest'])
def test_fields_reject_forged_or_moved_actual_and_pending_basis(c, monkeypatch, change):
    h, sid, run, calls, _, basis = setup(c, monkeypatch)
    pending(c, h, sid)
    four, metadata = c.portal.call(basis)
    if change == 'source_digest':
        metadata['agent_baseline_digest'] = 'f' * 64
    elif change == 'pending_action_digest':
        metadata['pending_action_digest'] = 'f' * 64
    else:
        four['config']['opaque']['count'] = 1
    with pytest.raises(HTTPException) as exc:
        run('/set system_prompt "Y"', metadata=metadata, baseline=four)
    assert exc.value.status_code == 409 and exc.value.detail == {'code': 'BUILDER_PENDING_PROPOSAL_CHANGED'}
    assert calls == []


@pytest.mark.parametrize('role,user,tenant', [(Role.USER, 'alice', None), (Role.ADMIN, 'bob', None), (Role.ADMIN, 'alice', 'other')])
def test_current_role_and_signed_identity_never_inherit_create_privileges(c, monkeypatch, role, user, tenant):
    h, _, run, calls, _, _ = setup(c, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        run('/create rag "public-exhibit.txt" keyword', who=Operator(user, tenant or h['X-Console-Tenant'], role))
    assert exc.value.status_code == 403 and calls == []


def test_scope_override_is_not_forwarded_or_executed(c, monkeypatch):
    _, _, run, calls, _, _ = setup(c, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        run('/set system_prompt "Y"', query='tenant_id=other')
    assert exc.value.status_code == 400 and calls == []


def test_unknown_command_is_fixed_invalid_and_has_no_model_evidence(c, monkeypatch):
    _, _, run, calls, _, _ = setup(c, monkeypatch)
    with pytest.raises(ExplicitCommandError):
        run('/unknown "PRIVATE_LITERAL"')
    assert calls == []


def test_create_model_rejects_existing_saved_target_without_changing_it(c, monkeypatch):
    h, _, run, calls, _, _ = setup(c, monkeypatch)
    body = {'agent_id': 'candidate-only', 'version': '1', 'system_prompt': 'existing',
            'model_alias': 'default-chat', 'harness': None, 'config': {}}
    assert c.post('/agents', headers=h, json=body).status_code == 201
    before = c.get('/agents', headers=h).json()
    with pytest.raises(plans.TemplateUnavailable):
        run('/create model local-standalone-generation-v1')
    assert c.get('/agents', headers=h).json() == before and calls == []


def test_bad_full_source_pin_is_fixed_template_failure_not_a_partial_draft(c, monkeypatch):
    _, _, run, _, raw, _ = setup(c, monkeypatch)
    raw['items'][0]['profile']['config']['synthetic_rag']['sha256'] = 'f' * 64
    with pytest.raises(plans.TemplateUnavailable) as exc:
        run('/create rag "public-exhibit.txt" keyword')
    assert exc.value.code == 'BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE'


def test_actual_pending_move_during_source_read_blocks_create_without_replacing_other_action(c, monkeypatch):
    h, sid, run, _, raw, _ = setup(c, monkeypatch)
    injected = []
    async def remote(request):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url='http://console') as api:
            response = await api.post('/builder/sessions/' + sid + '/proposals', headers=h, json={
                'request_id': 'other-explicit-user-proposal', 'expected_revision': 0,
                'draft': {'system_prompt': 'other human intent', 'model_alias': 'default-chat', 'harness': None, 'config': {}}})
        assert response.status_code == 201
        injected.append(response.json()['action']['id'])
        return httpx.Response(200, json=raw)
    monkeypatch.setattr(plans.builder_rag_candidates, '_transport', httpx.MockTransport(remote))
    with pytest.raises(HTTPException) as exc:
        run('/create rag "public-exhibit.txt" keyword')
    assert exc.value.status_code == 409 and exc.value.detail == {'code': 'BUILDER_PENDING_PROPOSAL_CHANGED'}
    detail = c.get('/builder/sessions/' + sid, headers=h).json()
    assert detail['session']['pending_action_id'] == injected[0] and len(detail['actions']) == 1
    assert c.get('/agents', headers=h).json() == []


def test_current_identity_revoked_before_return_never_returns_explicit_draft(c, monkeypatch):
    _, _, run, _, _, _ = setup(c, monkeypatch)
    checked = []
    async def identity(*args):
        checked.append(True)
        if len(checked) == 2:
            raise HTTPException(403, 'revoked')
    monkeypatch.setattr(plans, '_identity', identity)
    with pytest.raises(HTTPException) as exc:
        run('/create rag "public-exhibit.txt" keyword')
    assert exc.value.status_code == 403 and checked == [True, True]


def test_expired_pending_cannot_be_used_as_explicit_field_basis(c, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update
    h, sid, run, calls, _, _ = setup(c, monkeypatch)
    pending(c, h, sid)
    async def expire():
        async with plans.db.SessionLocal() as s:
            await s.execute(update(plans.db.BuilderActionRecord).where(
                plans.db.BuilderActionRecord.session_id == sid).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            await s.commit()
    c.portal.call(expire)
    with pytest.raises(HTTPException) as exc:
        run('/set system_prompt "Y"')
    assert exc.value.status_code == 409 and exc.value.detail == {'code': 'BUILDER_PENDING_PROPOSAL_CHANGED'}
    assert calls == []
