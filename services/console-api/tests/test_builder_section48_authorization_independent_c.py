"""Actual SQLite/HTTP denials, no models or authorizer monkeypatches.

Direct SQL below only revokes/initializes the synthetic authorization fixture;
no successful business operation is credited to SQL initialization.
"""
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from console_api import db


def initial(c, config=None):
    h = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': 's48-' + uuid4().hex}
    result = c.post('/builder/sessions', headers=h, json={'agent_id': 'public-target', 'version': '1'})
    assert result.status_code == 201
    sid = result.json()['session']['id']
    draft = {'system_prompt': 'Public independent fixture', 'model_alias': 'default-chat', 'harness': None,
             'config': config if config is not None else {'tools': [], 'extension': {'items': [False, None, 1]}}}
    result = c.post(f'/builder/sessions/{sid}/proposals', headers=h,
                    json={'request_id': uuid4().hex, 'expected_revision': 0, 'draft': draft})
    assert result.status_code == 201
    action = result.json()['action']
    result = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                    json={'payload_digest': action['payload_digest']})
    assert result.status_code == 200
    return h, sid, draft, result.json()['action']['result']


def test_real_persisted_assignment_revocation_denies_original_pending_confirmation(c):
    h, sid, draft, saved = initial(c)
    proposal = c.post(f'/builder/sessions/{sid}/proposals', headers=h,
                     json={'request_id': uuid4().hex, 'expected_revision': saved['revision'],
                           'draft': draft | {'system_prompt': 'New public wording'}})
    assert proposal.status_code == 201
    action = proposal.json()['action']

    async def revoke():
        async with db.SessionLocal() as session:
            await session.execute(delete(db.UserAgent).where(db.UserAgent.tenant_id == h['X-Console-Tenant'],
                                                             db.UserAgent.user == 'alice', db.UserAgent.agent_id == 'public-target'))
            await session.commit()
    c.portal.call(revoke)
    denied = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                    json={'payload_digest': action['payload_digest']})
    assert denied.status_code == 403
    assert denied.json()['detail'] == 'agent not assigned to operator'

    async def inspect():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.tenant_id == h['X-Console-Tenant'],
                                                                      db.AgentVersion.agent_id == 'public-target'))
            pending = await session.get(db.BuilderActionRecord, action['id'])
            return row.revision, row.system_prompt, row.config, pending.state
    revision, persona, config, state = c.portal.call(inspect)
    assert (revision, persona, config, state) == (saved['revision'], draft['system_prompt'], draft['config'], 'pending')


def test_rag_missing_terminal_token_denied_by_real_release_authorizer_without_state_write(c):
    h, _, _, saved = initial(c)

    async def seed_mount_fixture():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.tenant_id == h['X-Console-Tenant'],
                                                                      db.AgentVersion.agent_id == 'public-target'))
            row.config = {'tools': [], 'data_class': 'public', 'synthetic_rag': {
                'document_id': 'public-fixture', 'version': '1', 'sha256': 'a' * 64, 'top_k': 3}}
            await session.commit()
            return row.revision
    mounted_revision = c.portal.call(seed_mount_fixture)
    denied = c.post('/agents/public-target/versions/1/publish', headers=h,
                    json={'expected_revision': mounted_revision, 'canary_percent': 0,
                          'canary_allowlist': ['human:alice']})
    assert denied.status_code == 401, denied.json()
    assert denied.json()['detail'] == 'user token required'

    async def inspect():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.tenant_id == h['X-Console-Tenant'],
                                                                      db.AgentVersion.agent_id == 'public-target'))
            return row.revision, row.status, row.eval_run_ref
    assert c.portal.call(inspect) == (mounted_revision, 'draft', None)


@pytest.mark.parametrize("tool_fields", [{"tools": []}, {}, {"tools": ["ticket.get"]}],
                         ids=["none", "inherit", "selected"])
def test_three_modes_persist_exactly_without_implying_execution_authorization(c, tool_fields):
    config = tool_fields | {"extension": {"items": [False, None, 1], "unchanged": "public"}}
    h, sid, draft, saved = initial(c, config)
    assert saved["config"] == config
    observed = c.get(f"/builder/sessions/{sid}", headers=h)
    assert observed.status_code == 200
    baseline = observed.json()["baseline"]
    assert baseline["revision"] == saved["revision"] == 1
    for field in ["system_prompt", "model_alias", "harness", "config"]:
        assert baseline[field] == draft[field]
    assert ("tools" in baseline["config"]) == ("tools" in tool_fields)
    assert len(observed.json()["actions"]) == 1
    assert observed.json()["actions"][0]["state"] == "completed"


@pytest.fixture
def tool_observation_transport(monkeypatch):
    """Read-only upstream double; Console ownership/SQLite/parser remain real."""
    import httpx

    from console_api import capability_catalog
    from console_api.builder_contracts import payload_digest

    state = {'identity_calls': 0, 'catalog': 'a' * 64, 'mutate': None, 'patch': None, 'runtime_status': 200}

    async def handler(request):
        import json
        if request.url.path == '/v1/workbench/identity':
            state['identity_calls'] += 1
            if state['identity_calls'] == 2 and state['mutate']:
                await state['mutate']()
            return httpx.Response(200, json={'protocol': 'workbench-v1', 'auth_method': 'user',
                                           'tenant_id': state['tenant'], 'subject': 'human:alice', 'scope_id': 'c' * 64})
        assert request.method == 'POST' and request.url.path == '/v1/builder/tool-compatibility'
        if state['runtime_status'] != 200:
            return httpx.Response(state['runtime_status'], json={'detail': 'Current source rejected'})
        body = json.loads(request.content)
        cfg = body['payload']['config']
        mode = 'inherit' if 'tools' not in cfg else 'selected' if cfg['tools'] else 'none'
        names = cfg.get('tools', ['echo'])
        value = {'protocol': 'builder-tool-compatibility-v1', 'profile': 'bounded-local-text-v1',
                 'agent_id': body['agent_id'], 'version': body['version'], 'tenant_id': state['tenant'],
                 'subject': 'human:alice', 'config_digest': payload_digest(body['payload']), 'tool_mode': mode,
                 'effective_tools': names, 'catalog_digest': state['catalog'],
                 'configuration_support': {'status': 'supported_configuration' if mode == 'none' else 'unsupported',
                                           'reason_codes': [] if mode == 'none' else ['LOCAL_TEXT_REQUIRES_EXPLICIT_NO_TOOLS']},
                 'current_authorization': {'status': {'none': 'not_applicable', 'inherit': 'not_checked',
                                                     'selected': 'verified_current_read'}[mode],
                                           'tools': [{'name': n, 'schema_digest': 'b' * 64, 'decision': 'allow'}
                                                     for n in names] if mode == 'selected' else []},
                 'authorizes_actions': False, 'quality_eligible': False, 'executes_actions': False,
                 'snapshot_guaranteed': False}
        if state['patch']:
            state['patch'](value)
        return httpx.Response(200, json=value)
    monkeypatch.setattr(capability_catalog, '_runtime_transport', httpx.MockTransport(handler))
    return state


def test_expected_catalog_drift_is_http409_and_never_writes(c, tool_observation_transport):
    h, sid, _, saved = initial(c, {'tools': ['ticket.get']})
    state = tool_observation_transport
    state['tenant'] = h['X-Console-Tenant']
    result = c.get(f'/builder/sessions/{sid}/tool-compatibility?expected_catalog_digest=' + 'f' * 64,
                   headers=h | {'X-AI-User-Token': 'public-synthetic-terminal-token'})
    assert result.status_code == 409
    baseline = c.get(f'/builder/sessions/{sid}', headers=h).json()['baseline']
    assert baseline['revision'] == saved['revision'] and baseline['config'] == saved['config']


def test_current_runtime_tool_denial_is_http403_no_fallback(c, tool_observation_transport):
    h, sid, _, saved = initial(c, {'tools': ['ticket.get']})
    tool_observation_transport.update(tenant=h['X-Console-Tenant'], runtime_status=403)
    result = c.get(f'/builder/sessions/{sid}/tool-compatibility',
                   headers=h | {'X-AI-User-Token': 'public-synthetic-terminal-token'})
    assert result.status_code == 403
    baseline = c.get(f'/builder/sessions/{sid}', headers=h).json()['baseline']
    assert baseline['revision'] == saved['revision'] and baseline['config'] == saved['config']


def test_same_revision_zero_to_false_drift_cannot_survive_second_snapshot(c, tool_observation_transport):
    from sqlalchemy import update
    h, sid, _, saved = initial(c, {'tools': [], 'extension': {'flag': 0}})
    state = tool_observation_transport
    state['tenant'] = h['X-Console-Tenant']

    async def mutate():
        async with db.SessionLocal() as session:
            await session.execute(update(db.AgentVersion).where(db.AgentVersion.tenant_id == h['X-Console-Tenant'],
                                                                db.AgentVersion.agent_id == 'public-target')
                                  .values(config={'tools': [], 'extension': {'flag': False}}, revision=saved['revision']))
            await session.commit()
    state['mutate'] = mutate
    result = c.get(f'/builder/sessions/{sid}/tool-compatibility',
                   headers=h | {'X-AI-User-Token': 'public-synthetic-terminal-token'})
    assert result.status_code == 409


def test_selected_current_allow_never_becomes_supported_text_configuration(c, tool_observation_transport):
    h, sid, _, _ = initial(c, {'tools': ['ticket.get']})
    state = tool_observation_transport
    state['tenant'] = h['X-Console-Tenant']
    state['patch'] = lambda value: value.update(configuration_support={'status': 'supported_configuration', 'reason_codes': []})
    result = c.get(f'/builder/sessions/{sid}/tool-compatibility',
                   headers=h | {'X-AI-User-Token': 'public-synthetic-terminal-token'})
    assert result.status_code == 502


def test_two_real_routes_bind_saved_revision_without_faking_equal_session_metadata(c, tool_observation_transport):
    h, sid, _, saved = initial(c)
    tool_observation_transport['tenant'] = h['X-Console-Tenant']
    terminal = h | {'X-AI-User-Token': 'public-synthetic-terminal-token'}
    session_result = c.get(f'/builder/sessions/{sid}/tool-compatibility', headers=terminal)
    generic_result = c.get('/agents/public-target/versions/1/tool-compatibility', headers=terminal)
    assert session_result.status_code == generic_result.status_code == 200
    assert session_result.headers['cache-control'] == generic_result.headers['cache-control'] == 'no-store'
    left, right = session_result.json(), generic_result.json()
    observed = c.get(f'/builder/sessions/{sid}', headers=h).json()
    assert left.pop('console_binding') == {
        'revision': saved['revision'], 'status': 'draft', 'session_revision': observed['session']['revision']}
    assert right.pop('console_binding') == {'revision': saved['revision'], 'status': 'draft', 'session_revision': None}
    assert left == right
    assert observed['baseline']['revision'] == saved['revision']
