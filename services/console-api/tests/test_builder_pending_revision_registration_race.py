"""Independent regression: prepare refresh must not adopt another planning claim."""
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from sqlalchemy import func, select, update
from test_builder_pending_revision_conversation import prepare

from console_api import builder_conversation as conversation
from console_api import builder_pending_revisions as revisions
from console_api import db


def test_pending_revision_registration_does_not_adopt_concurrent_claim_via_identity_refresh(c, monkeypatch):
    headers, sid, _, old, body = prepare(c, monkeypatch)
    original = revisions.prepare_pending_revision
    injected = []
    observed_active_at_rpc = []
    async def raced(session, current_sid, op, **kwargs):
        assert current_sid == sid
        # The real handler already observed no active turn. A different request
        # now commits its proper revision CAS and planning row on a new session.
        async with db.SessionLocal() as second:
            row = await second.get(db.BuilderSession, sid)
            result = await second.execute(update(db.BuilderSession).where(
                db.BuilderSession.id == sid, db.BuilderSession.revision == row.revision,
                db.BuilderSession.pending_action_id == old['id']).values(revision=row.revision + 1))
            assert result.rowcount == 1
            stamp = datetime.now(UTC)
            second.add(db.BuilderConversationTurn(id=uuid4().hex, session_id=sid,
                tenant_id=op.tenant, user_id=op.user, request_id='other-frozen-planning',
                input={'message': 'another explicit revision'}, input_digest='a' * 64,
                state='planning', result=None, created_at=stamp, updated_at=stamp))
            await second.commit()
            injected.append(True)
        # Its refresh previously overwrote the handler's target.revision with
        # that later claim, incorrectly making the stale handler's CAS succeed.
        return await original(session, current_sid, op, **kwargs)
    async def planner(request):
        async with db.SessionLocal() as s:
            count = await s.scalar(select(func.count()).select_from(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.session_id == sid, db.BuilderConversationTurn.state == 'planning'))
        observed_active_at_rpc.append(count)
        return httpx.Response(503, json={})  # Fault witness never invokes LLM.
    monkeypatch.setattr(revisions, 'prepare_pending_revision', raced)
    monkeypatch.setattr(conversation, '_transport', httpx.MockTransport(planner))
    response = c.post(f'/builder/sessions/{sid}/conversation', headers=headers, json=body)
    assert injected == [True]
    assert response.status_code == 409, f'planning RPC observed active counts {observed_active_at_rpc}'
    assert observed_active_at_rpc == []
