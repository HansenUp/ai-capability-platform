"""Fixed Console V25 adapter over the V24 source/selector implementation.

Native evidence is V9, record wire remains V8. No HTTP/native/body value can
select this private version context, and no legacy module constants are changed.
"""

from __future__ import annotations

import sys

from console_api import builder_multiturn_v24_service as base

PROFILE = "managed-builder-v25"
POLICY = "builder-managed-staged-decision-v9"
NATIVE_PROTOCOL = "builder-staged-native-functions-v9"
RECORD_PROTOCOL = base.NATIVE_PROTOCOL
CALLBACK_PROTOCOL = base.CALLBACK_PROTOCOL
WITNESS_PROTOCOL = base.WITNESS_PROTOCOL
_bind_plan_input = base._bind_plan_input


def _sync(function, *args, **kwargs):
    with base._version_scope(base._V25_PROVIDER):
        return function(*args, **kwargs)


async def _async(function, *args, **kwargs):
    with base._version_scope(base._V25_PROVIDER):
        return await function(*args, **kwargs)


def reconstruct_record(bundle, arguments, plan_input):
    return _sync(base.reconstruct_record, bundle, arguments, plan_input)


def validate_candidate(bundle, plan_input, envelope, selection, candidate, **resources):
    return _sync(base.validate_candidate, bundle, plan_input, envelope, selection, candidate, **resources)


async def _fresh(sid, tid, body, op):
    return await _async(base._fresh, sid, tid, body, op)


async def execute_callback(sid, tid, body, request, op):
    return await _async(base.execute_callback, sid, tid, body, request, op)


async def authorize_callback(sid, tid, body, request, op):
    return await _async(base.authorize_callback, sid, tid, body, request, op)


async def current_resources(initial, request, op, record):
    return await _async(base.current_resources, initial, request, op, record)


def _resources_equal(first, second):
    return base.resources_equal(first, second)


def checked_witness(value):
    return _sync(base.checked_witness, value)


def make_witness(initial, envelope, selection, candidate, **resources):
    return _sync(base.make_witness, initial, envelope, selection, candidate, **resources)


def bind_action_payload(payload, witness):
    return _sync(base.bind_action_payload, payload, witness)


async def attach_original_witness(session, turn, **kwargs):
    return await _async(base.attach_original_witness, session, turn, **kwargs)


async def requires_guard(session, sid, aid, op):
    from console_api import builder_multiturn_confirm_v1 as common

    return await common.requires_guard(session, sid, aid, op, version_service=sys.modules[__name__])


async def validate_confirmation(sid, aid, request, op):
    from console_api import builder_multiturn_confirm_v1 as common

    return await common.validate_confirmation(sid, aid, request, op, version_service=sys.modules[__name__])


def cas_predicate(guard, *, after_claim=False):
    return base.cas_predicate(guard, after_claim=after_claim)
