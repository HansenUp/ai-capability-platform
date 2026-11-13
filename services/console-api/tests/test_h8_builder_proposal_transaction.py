"""Proposal staging can roll back with its owning planner-result transaction."""
from uuid import uuid4

import pytest

from console_api import builder_sessions as builder, db
from console_api.auth import Operator, Role


@pytest.mark.asyncio
async def test_staged_proposal_has_no_independent_commit_when_planner_receipt_fails(c):
    tenant = 'proposal-atomic-' + uuid4().hex
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant}
    created = c.post('/builder/sessions', headers=headers, json={'agent_id': 'target', 'version': '1'})
    assert created.status_code == 201
    sid = created.json()['session']['id']
    op = Operator('alice', tenant, Role.ADMIN)
    with pytest.raises(RuntimeError, match='planner receipt interrupted'):
        async with db.SessionLocal.begin() as session:
            proposed = await builder.create_proposal(sid, builder.ProposalInput(
                request_id='same-planner-turn', expected_revision=0,
                draft={'system_prompt': 'public synthetic persona', 'config': {'extension': {'keep': True}}}
            ), op, session)
            assert proposed['action']['state'] == 'pending'
            raise RuntimeError('planner receipt interrupted')
    recovered = c.get('/builder/sessions/' + sid, headers=headers)
    assert recovered.status_code == 200
    assert recovered.json()['actions'] == []
    assert recovered.json()['session']['pending_action_id'] is None
    assert recovered.json()['session']['revision'] == 1
    assert c.get('/agents', headers=headers).json() == []
    # The same request can be explicitly staged after rollback: no phantom claim.
    response = c.post('/builder/sessions/' + sid + '/proposals', headers=headers, json={
        'request_id': 'same-planner-turn', 'expected_revision': 0,
        'draft': {'system_prompt': 'public synthetic persona', 'config': {'extension': {'keep': True}}},
    })
    assert response.status_code == 201
    assert len(c.get('/builder/sessions/' + sid, headers=headers).json()['actions']) == 1
