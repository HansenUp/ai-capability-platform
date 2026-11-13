"""Ordinary APIs cannot create, mutate, run or read private Builder agents/runs."""
from dataclasses import replace
from functools import partial
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ai_contract import ToolSpec
from runtime.api.auth import Principal, current_principal
from runtime.execution import builder_managed_definition as definition
from runtime.loop import runner, toolbroker
from runtime.main import app
from runtime.state import db


@pytest.mark.parametrize('override', [
    {'agent_id': 'platform-builder-attempt'}, {'harness': 'managed-builder'}, {'config': {'managed_builder': {}}},
])
def test_public_admin_cannot_create_managed_definition(client, override):
    body = {'agent_id': 'ordinary-' + uuid4().hex[:12], 'version': '1', **override}
    assert client.post('/admin/agents', json=body).status_code == 403


def test_existing_managed_agent_and_run_use_private_admission_only(client, monkeypatch):
    tenant = uuid4().hex
    principal = Principal('human:alice', tenant_id=tenant, roles=frozenset({'platform-admin'}))
    monkeypatch.setitem(app.dependency_overrides, current_principal, lambda: principal)
    async def seed():
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(**definition.canonical_fields(tenant, definition.VERSION), status='draft', rollout_percent=0)
            session.add(agent)
            await session.commit()
        rid = await runner.create_run(agent, principal.subject, definition.runtime_session_id(uuid4().hex))
        return agent.agent_id, rid
    aid, rid = client.portal.call(seed)
    assert client.post(f'/admin/agents/{aid}/versions/{definition.VERSION}/publish', json={'eval_passed': True}).status_code == 403
    assert client.put(f'/admin/agents/{aid}/versions/{definition.VERSION}/rollout', json={'percent': 100}).status_code == 403
    request = {'agent_id': aid, 'agent_version': definition.VERSION, 'messages': [{'role': 'user', 'content': 'hello'}], 'stream': False}
    assert client.post('/v1/messages', json=request).status_code == 404
    assert client.post('/v1/runs', json={'agent_id': aid, 'agent_version': definition.VERSION,
                                      'input': request['messages']}).status_code == 404
    for suffix in ('', '/events', '/stream'):
        assert client.get(f'/v1/runs/{rid}{suffix}').status_code == 404
    assert client.post(f'/v1/runs/{rid}/resume', json={}).status_code == 404
    assert client.post(f'/v1/runs/{rid}/cancel', json={}).status_code == 404
    listing = client.get('/v1/runs')
    assert listing.status_code == 200 and rid not in listing.text
    async def read():
        async with db.SessionLocal() as session:
            row = await session.get(db.Run, rid)
            return row.state
    assert client.portal.call(read) == 'submitted'


def test_ordinary_tool_with_same_name_keeps_existing_dispatch(client, monkeypatch):
    ordinary = db.AgentVersion(agent_id='ordinary', version='1', tenant_id='default', config={})
    tool = ToolSpec(name='discover_tools', description='Ordinary Gateway tool with a coinciding name', capability_id='cap.ordinary.read')
    seen = []
    async def gateway(*args):
        seen.append(args[0].name)
        return {'ordinary_gateway_tool': True}
    monkeypatch.setattr(toolbroker, 'settings', replace(toolbroker.settings, tool_dispatch='gateway'))
    monkeypatch.setattr(toolbroker, '_dispatch_via_gateway', gateway)
    value = client.portal.call(partial(toolbroker.execute_tool, tool, {}, rc=SimpleNamespace(agent=ordinary)))
    assert value == {'ordinary_gateway_tool': True} and seen == ['discover_tools']
