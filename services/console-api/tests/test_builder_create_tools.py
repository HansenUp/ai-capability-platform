"""Contract/source race tests; gateway responses are fixtures, not authority proof."""
import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from console_api import builder_create_tools as module
from console_api.auth import Operator, Role


def run(value):
    return asyncio.run(value)


def setup(monkeypatch):
    op = Operator(user='alice', tenant=uuid4().hex, role=Role.ADMIN)
    seen = []
    async def identity(token, operator):
        assert token == 'signed-human' and operator == op  # noqa: S105 - synthetic fixture
        return 'human:alice'
    async def target(sid, operator):
        assert sid == 'owned-session' and operator == op
        return 'actual-target', '1', 3
    async def gateway(*args, **kwargs):
        seen.append((args, kwargs))
        return httpx.Response(200, json={'items': [], 'degraded': True})
    monkeypatch.setattr(module.capabilities, '_identity', identity)
    monkeypatch.setattr(module, '_target', target)
    monkeypatch.setattr(module.gateway_client, 'request', gateway)
    return op, seen


def request(query='query=weather'):
    return Request({'type':'http','method':'GET','path':'/', 'query_string':query.encode(),
                    'headers':[(b'x-ai-user-token', b'signed-human')]})


def test_actual_target_request_no_writes_and_empty_is_real_empty(monkeypatch):
    op, seen = setup(monkeypatch)
    result = run(module.catalog('owned-session', request(), 'weather', 5, op))
    assert seen[0][1]['json'] == {'query':'weather','agent_id':'actual-target',
        'agent_version':'1','agent_tenant':op.tenant,'scope':None,'limit':5,'taint':[]}
    assert seen[0][1]['user_token'] == 'signed-human'  # noqa: S105 - synthetic fixture
    assert result['tools'] == [] and result['selection_status'] == 'no_verified_matches'
    assert result['create_context'] and result['selection_is_authorization'] is False


@pytest.mark.parametrize('query', ['query=x&source_agent=other','query=x&scope=*','query=x&query=y'])
def test_overrides_rejected_before_source(monkeypatch, query):
    op, seen = setup(monkeypatch)
    with pytest.raises(HTTPException) as error:
        run(module.catalog('owned-session', request(query), 'x', 5, op))
    assert error.value.status_code == 400 and seen == []


@pytest.mark.parametrize('status', [401,403,503])
def test_source_denial_not_empty(monkeypatch, status):
    op, _ = setup(monkeypatch)
    async def gateway(*args, **kwargs):
        return httpx.Response(status, json={})
    monkeypatch.setattr(module.gateway_client, 'request', gateway)
    with pytest.raises(HTTPException) as error:
        run(module.catalog('owned-session', request(), 'weather', 5, op))
    assert error.value.status_code == (status if status in {401,403} else 502)


def test_late_saved_or_changed_target_drops_result(monkeypatch):
    op, _ = setup(monkeypatch)
    count = 0
    async def target(*args):
        nonlocal count
        count += 1
        return 'actual-target', '1', 3 if count == 1 else 4
    monkeypatch.setattr(module, '_target', target)
    with pytest.raises(HTTPException) as error:
        run(module.catalog('owned-session', request(), 'weather', 5, op))
    assert error.value.status_code == 409


def test_late_identity_revocation_drops_result(monkeypatch):
    op, _ = setup(monkeypatch)
    count = 0
    async def identity(*args):
        nonlocal count
        count += 1
        if count == 2:
            raise HTTPException(403, 'revoked')
        return 'human:alice'
    monkeypatch.setattr(module.capabilities, '_identity', identity)
    with pytest.raises(HTTPException) as error:
        run(module.catalog('owned-session', request(), 'weather', 5, op))
    assert error.value.status_code == 403


@pytest.mark.parametrize('change', ['foreign','duplicate','invalid'])
def test_bad_source_projection_rejected(monkeypatch, change):
    op, _ = setup(monkeypatch)
    item = dict(id='weather-id',name='weather.name',description='Weather',input_schema={},
                risk_level='read',data_class='public',system='weather',tenant=op.tenant,decision='allow')
    if change == 'foreign':
        item['tenant'] = 'other'
    if change == 'invalid':
        item['decision'] = 'deny'
    async def gateway(*args, **kwargs):
        return httpx.Response(200, json={'items':[item,item] if change == 'duplicate' else [item], 'degraded':True})
    monkeypatch.setattr(module.gateway_client, 'request', gateway)
    with pytest.raises(HTTPException) as error:
        run(module.catalog('owned-session', request(), 'weather', 5, op))
    assert error.value.status_code == 502


def test_real_gateway_asgi_signed_human_existing_policy_and_binding(monkeypatch):
    """Actual Gateway + Policy ASGI, ES256 verification; no fabricated search result.

    Explicit existing baseline is local-only; this is not a browser/Runner proof.
    Console owned target and runtime identity boundaries are separately tested.
    """
    import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec
    from jwt.algorithms import ECAlgorithm

    from capability_gateway import auth, config, state
    from capability_gateway.catalog import MemoryCatalog
    from capability_gateway.main import app as gateway_app
    from capability_gateway.registry import SEED, Binding
    from policy_service import main as policy

    op, _ = setup(monkeypatch)
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = ECAlgorithm.to_jwk(key.public_key(), as_dict=True) | {'kid':'integration-key','use':'sig','alg':'ES256'}
    def signed(claims):
        return jwt.encode({'iss':'http://local-idp','iat':int(time.time()),'exp':int(time.time())+300}|claims,
                          key, algorithm='ES256',headers={'kid':'integration-key'})
    user = signed({'sub':'human:alice','tenant':op.tenant,'aud':'ai-runtime','azp':'portal-web'})
    service = signed({'sub':'service-account-console-api','azp':'console-api','aud':'capability-gateway'})
    policy_transport = httpx.ASGITransport(app=policy.app)
    class Upstreams(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            if req.url.host == 'local-idp':
                return httpx.Response(200,json={'keys':[jwk]})
            return await policy_transport.handle_async_request(req)
    monkeypatch.setattr(policy,'settings',policy.Settings('baseline','http://unused',1.0,'dev'))
    monkeypatch.setattr(config,'KEYCLOAK_TOKEN_URL','http://local-idp/token')
    monkeypatch.setattr(config,'JWT_ISSUER','http://local-idp')
    monkeypatch.setattr(config,'JWKS_URL','http://local-idp/jwks')
    monkeypatch.setattr(config,'SERVICE_AUDIENCE','capability-gateway')
    monkeypatch.setattr(config,'USER_AUDIENCE',frozenset({'ai-runtime'}))
    monkeypatch.setattr(config,'TRUSTED_CALLERS',frozenset({'console-api'}))
    monkeypatch.setattr(config,'POLICY_URL','http://policy')
    monkeypatch.setattr(config,'transport',Upstreams())
    monkeypatch.setattr(state,'es',None)
    cap = SEED[0].model_copy(update={'tenant':op.tenant})
    monkeypatch.setattr(state,'catalog',MemoryCatalog([cap],[Binding(agent_id='*',capability_id=cap.id,kind='discoverable')]))
    monkeypatch.setenv('EMBED_PROVIDER','hash')
    auth.reset_for_tests()
    async def actual_gateway(*args, **kwargs):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway_app),base_url='http://gateway') as client:
            return await client.post(args[1],json=kwargs['json'],headers={
                'Authorization':f'Bearer {service}','X-AI-User-Token':user})
    monkeypatch.setattr(module.gateway_client,'request',actual_gateway)
    try:
        result = run(module.catalog('owned-session',request(),cap.name,5,op))
        assert [item['id'] for item in result['tools']] == [cap.id]
        assert result['tools'][0]['decision'] == 'allow'
        monkeypatch.setattr(state,'catalog',MemoryCatalog([cap],[Binding(agent_id='other-target',capability_id=cap.id,kind='discoverable')]))
        assert run(module.catalog('owned-session',request(),cap.name,5,op))['tools'] == []
        monkeypatch.setattr(state,'catalog',MemoryCatalog([cap],[Binding(agent_id='actual-target',capability_id=cap.id,kind='discoverable')]))
        assert len(run(module.catalog('owned-session',request(),cap.name,5,op))['tools']) == 1
        parts = user.split('.')
        parts[2] = ('A' if parts[2][0] != 'A' else 'B') + parts[2][1:]
        user = '.'.join(parts)
        with pytest.raises(HTTPException) as denied:
            run(module.catalog('owned-session',request(),cap.name,5,op))
        assert denied.value.status_code == 401
    finally:
        auth.reset_for_tests()
