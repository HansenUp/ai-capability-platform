"""Shared draft and Builder target APIs preserve the platform namespace."""
from uuid import uuid4

import pytest


@pytest.mark.parametrize('override', [
    {'agent_id': 'platform-builder-attempt'}, {'harness': 'managed-builder'}, {'config': {'managed_builder': {}}},
])
def test_shared_draft_rejects_managed_definition(c, override):
    headers = {'X-Console-User': 'alice', 'X-Console-Tenant': uuid4().hex, 'X-Console-Role': 'ADMIN'}
    response = c.post('/agents', headers=headers, json={'agent_id': 'ordinary', 'version': '1', **override})
    assert response.status_code == 403
    assert c.get('/agents', headers=headers).json() == []


def test_builder_cannot_create_recursive_managed_target(c):
    headers = {'X-Console-User': 'alice', 'X-Console-Tenant': uuid4().hex, 'X-Console-Role': 'ADMIN'}
    response = c.post('/builder/sessions', headers=headers, json={'agent_id': 'platform-builder-attempt', 'version': '1'})
    assert response.status_code == 403
    assert c.get('/builder/sessions', headers=headers).json()['sessions'] == []
