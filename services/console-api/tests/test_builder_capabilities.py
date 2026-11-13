from uuid import uuid4

import pytest
from fastapi import HTTPException

from console_api import builder_capabilities as bridge


def setup(c, monkeypatch, saved=False):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex,
         "X-AI-User-Token": "synthetic"}
    if saved:
        assert c.post('/agents', headers=h, json={"agent_id": "bound", "version": "1", "expected_revision": 0}).status_code == 201
    sid = c.post('/builder/sessions', headers=h, json={"agent_id": "bound", "version": "1"}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(bridge.capabilities, '_identity', identity)
    return h, sid


@pytest.mark.parametrize('category,suffix', [('skills', '')])
def test_unsaved_target_is_explicitly_unsupported_without_creating_agent(c, monkeypatch, category, suffix):
    h, sid = setup(c, monkeypatch)
    response = c.get(f'/builder/sessions/{sid}/capabilities/{category}{suffix}', headers=h)
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'unsupported'
    assert c.get('/agents', headers=h).json() == []


def test_saved_tool_catalog_preserves_real_scope_and_backend_refusal(c, monkeypatch):
    h, sid = setup(c, monkeypatch, saved=True)
    seen = []
    async def catalog(request, response, agent, version, query, limit, op):
        seen.append((agent, version, query, op.user))
        return {"tools": [{"id": "authorized", "version": "1"}], "complete": False}
    monkeypatch.setattr(bridge.capabilities, 'capability_catalog', catalog)
    path = f'/builder/sessions/{sid}/capabilities/tools?query=weather'
    response = c.get(path, headers=h)
    assert response.status_code == 200
    assert seen == [('bound', '1', 'weather', 'alice')]
    assert response.json()['catalog']['tools'][0]['id'] == 'authorized'
    async def revoked(*args):
        raise HTTPException(403, 'revoked')
    monkeypatch.setattr(bridge.capabilities, 'capability_catalog', revoked)
    assert c.get(path, headers=h).status_code == 403
    assert c.get(path + '&agent_id=foreign', headers=h).status_code == 400
    assert c.get(path, headers=h | {'X-Console-User': 'bob'}).status_code == 404


def test_new_resource_catalog_uses_create_context_only(c, monkeypatch):
    h, sid = setup(c, monkeypatch)
    async def catalog(request, kind, limit, op):
        return {"protocol": "builder-create-context-v1", "resources": {"items": [], "complete": False}}
    monkeypatch.setattr(bridge.builder_discovery, 'create_context', catalog)
    response = c.get(f'/builder/sessions/{sid}/capabilities/resources', headers=h)
    assert response.status_code == 200
    assert response.json()['catalog']['protocol'] == 'builder-create-context-v1'
    assert c.get('/agents', headers=h).json() == []


def test_unsaved_tools_use_actual_target_helper(c, monkeypatch):
    from console_api import builder_create_tools
    h, sid = setup(c, monkeypatch)
    seen = []
    async def catalog(actual_sid, request, query, limit, op):
        seen.append((actual_sid, query, limit, op.user))
        return {"agent_id":"bound", "version":"1", "tools":[], "complete":False,
                "create_context":True, "selection_is_authorization":False}
    monkeypatch.setattr(builder_create_tools, 'catalog', catalog)
    response = c.get(f'/builder/sessions/{sid}/capabilities/tools?query=weather', headers=h)
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'verified_current_catalog'
    assert seen == [(sid, 'weather', 20, 'alice')]
    assert c.get('/agents', headers=h).json() == []


def test_unsaved_tool_helper_owned_scope_and_session_race(c, monkeypatch):
    import httpx
    from sqlalchemy import select

    from console_api import builder_create_tools, db
    h, sid = setup(c, monkeypatch)
    calls = []
    async def source(*args, **kwargs):
        calls.append(kwargs['json'])
        return httpx.Response(200, json={'items': [], 'degraded': True})
    monkeypatch.setattr(builder_create_tools.gateway_client, 'request', source)
    path = f'/builder/sessions/{sid}/capabilities/tools?query=weather'
    response = c.get(path, headers=h)
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    assert response.json()['catalog']['session_revision'] == 1
    assert calls[-1]['agent_id'] == 'bound'
    assert c.get(path, headers=h | {'X-Console-User': 'bob'}).status_code == 404
    assert c.get(path, headers=h | {'X-Console-Tenant': 'foreign'}).status_code == 404
    assert c.get(path+'&source_agent=other', headers=h).status_code == 400
    assert len(calls) == 1
    async def racing_source(*args, **kwargs):
        async with db.SessionLocal() as s:
            row = await s.scalar(select(db.BuilderSession).where(db.BuilderSession.id == sid))
            row.revision += 1
            await s.commit()
        return httpx.Response(200, json={'items': [], 'degraded': True})
    monkeypatch.setattr(builder_create_tools.gateway_client, 'request', racing_source)
    assert c.get(path, headers=h).status_code == 409
    assert c.get('/agents', headers=h).json() == []
