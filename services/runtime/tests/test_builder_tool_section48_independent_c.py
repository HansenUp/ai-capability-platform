"""Independent signed-JWT boundary counterexamples, scripted Gateway only, native0."""
import httpx
import pytest
from test_auth import idp  # noqa: F401
from test_builder_tool_compatibility_v1 import boundary  # noqa: F401

from runtime.execution import builder_tool_compatibility_v1 as compat


def test_schema_extension_zero_to_false_is_not_same_catalog(boundary, monkeypatch):  # noqa: F811
    client, body, state, headers = boundary
    body['payload']['config']['tools'] = ['ticket.get']
    original = compat.gateway_client.request

    async def changed(method, path, **kwargs):
        response = await original(method, path, **kwargs)
        if path == '/capabilities':
            value = response.json()
            for spec in value['tools']:
                # C批C2：第 1 次目录读是 admitted scope 派生（不校验 schema）；漂移注入
                # 在双读的第 1 次校验读上，双读摘要不一致 → 409。
                spec['input_schema']['x-public-stamp'] = 0 if state['catalog_calls'] == 2 else False
            return httpx.Response(200, json=value)
        return response
    monkeypatch.setattr(compat.gateway_client, 'request', changed)
    result = client.post('/v1/builder/tool-compatibility', json=body, headers=headers)
    assert result.status_code == 409
    assert state['catalog_calls'] == 3
    assert all(path in {'/capabilities', '/authz/check'} for _, path, _, _ in state['calls'])


def test_second_policy_read_requires_approval_and_cannot_reuse_first_allow(boundary, monkeypatch):  # noqa: F811
    client, body, state, headers = boundary
    body['payload']['config']['tools'] = ['ticket.search']
    original = compat.gateway_client.request
    checks = []

    async def changed(method, path, **kwargs):
        response = await original(method, path, **kwargs)
        if path == '/authz/check':
            checks.append(kwargs['json'])
            if len(checks) == 2:
                return httpx.Response(200, json={'decision': 'require_approval', 'reason': 'current_policy_changed'})
        return response
    monkeypatch.setattr(compat.gateway_client, 'request', changed)
    result = client.post('/v1/builder/tool-compatibility', json=body, headers=headers)
    assert result.status_code == 403
    assert len(checks) == 2 and all(row['approved'] is False for row in checks)
    # C批C2：目录派生读 + 双读（2 次 catalog）。
    assert state['catalog_calls'] == 3


@pytest.mark.parametrize('override', [{'tenant_id': 'foreign'}, {'subject': 'human:other'}, {'role': 'PLATFORM_ADMIN'}])
def test_signed_caller_cannot_override_scope_in_snapshot(boundary, override):  # noqa: F811
    client, body, state, headers = boundary
    result = client.post('/v1/builder/tool-compatibility', json=body | override, headers=headers)
    assert result.status_code == 422
    assert state['calls'] == []
