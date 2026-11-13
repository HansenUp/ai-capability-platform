"""Owned synthetic test barrier around a real first tool observation, never a model stub."""
import asyncio

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select


def install(app):
    from console_api import builder_managed_tools as tools
    from console_api import builder_sessions, db
    from console_api.auth import Operator, Role, require
    from console_api.capability_catalog import _identity, _token

    class BarrierInput(BaseModel):
        model_config = ConfigDict(extra='forbid', strict=True)
        session_id: str = Field(pattern=r'^[a-f0-9]{32,64}$')
        request_id: str = Field(min_length=1, max_length=128)

    slot = {}
    dispatch = tools.dispatch

    async def owner(request, op):
        await _identity(_token(request), op)
        if slot and slot['owner'] != (op.tenant, op.user):
            raise HTTPException(404, 'Owned synthetic barrier unavailable')

    @app.post('/__fixture/managed-builder/barrier')
    async def configure(body: BarrierInput, request: Request, op: Operator = Depends(require(Role.ADMIN))):
        await owner(request, op)
        async with db.SessionLocal() as session:
            await builder_sessions.owned_session(session, body.session_id, op)
        if slot and not slot['released'].is_set():
            raise HTTPException(409, 'One owned barrier is already registered')
        slot.clear()
        slot.update(owner=(op.tenant, op.user), sid=body.session_id, request_id=body.request_id,
                    entered=asyncio.Event(), released=asyncio.Event(), turn_id=None)
        return {'registered': True, 'native_model_stub': False}

    @app.get('/__fixture/managed-builder/barrier')
    async def status(request: Request, op: Operator = Depends(require(Role.ADMIN))):
        await owner(request, op)
        return {'registered': bool(slot), 'entered': bool(slot and slot['entered'].is_set()),
                'released': bool(slot and slot['released'].is_set()), 'turn_id': slot.get('turn_id')}

    @app.post('/__fixture/managed-builder/barrier/release')
    async def release(request: Request, op: Operator = Depends(require(Role.ADMIN))):
        await owner(request, op)
        if slot:
            slot['released'].set()
        return {'released': True}

    async def barrier_dispatch(sid, tid, body, request, op):
        result = await dispatch(sid, tid, body, request, op)
        if (slot and not slot['entered'].is_set() and slot['sid'] == sid
                and slot['owner'] == (op.tenant, op.user) and body.tool_call['name'] == 'read_current_draft'):
            async with db.SessionLocal() as session:
                turn = await session.scalar(select(db.BuilderConversationTurn).where(
                    db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.session_id == sid))
                matched = turn is not None and turn.request_id == slot['request_id']
            if matched:
                slot['turn_id'] = tid
                slot['entered'].set()
                async with asyncio.timeout(90):
                    await slot['released'].wait()
                await tools.source(sid, tid, body, op)  # Late cancellation must discard even a previously read result.
        return result

    tools.dispatch = barrier_dispatch
