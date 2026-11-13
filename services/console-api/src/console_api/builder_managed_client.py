"""Human-bound private Runtime transport; no local imitation of a tool loop."""
from __future__ import annotations

import asyncio
import os
import re
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy import exists, select, update

from ai_contract.builder_managed_transport import HEADER, admission_payload, sign_packet

from . import builder_managed_native_proof as native_proof
from . import builder_sessions as sessions
from . import capability_catalog as catalog
from . import db
from .builder_contracts import DraftPayload, payload_digest

_transport = None
_PROFILE_POLICIES = {'managed-builder-v1': 'builder-managed-tool-decision-v9',
                     'managed-builder-v2': 'builder-managed-tool-decision-v10',
                     'managed-builder-v3': 'builder-managed-tool-decision-v11',
                     'managed-builder-v4': 'builder-managed-tool-decision-v12',
                     'managed-builder-v5': 'builder-managed-tool-decision-v13',
                     'managed-builder-v6': 'builder-managed-tool-decision-v14',
                     'managed-builder-v7': 'builder-managed-tool-decision-v15',
                     'managed-builder-v8': 'builder-managed-tool-decision-v16',
                     'managed-builder-v9': 'builder-managed-tool-decision-v17',
                     'managed-builder-v10': 'builder-managed-tool-decision-v18',
                     'managed-builder-v11': 'builder-managed-tool-decision-v19',
                     'managed-builder-v12': 'builder-managed-tool-decision-v20',
                     'managed-builder-v13': 'builder-managed-tool-decision-v21',
                     'managed-builder-v14': 'builder-managed-tool-decision-v22',
                     'managed-builder-v15': 'builder-managed-tool-decision-v23',
                     'managed-builder-v16': 'builder-managed-tool-decision-v24',
                     'managed-builder-v17': 'builder-managed-staged-decision-v1',
                     'managed-builder-v18': 'builder-managed-staged-decision-v2',
                     'managed-builder-v19': 'builder-managed-staged-decision-v3',
                     'managed-builder-v20': 'builder-managed-staged-decision-v4',
                     'managed-builder-v21': 'builder-managed-staged-decision-v5',
                     'managed-builder-v22': 'builder-managed-staged-decision-v6',
                     'managed-builder-v24': 'builder-managed-staged-decision-v8',
                     'managed-builder-v25': 'builder-managed-staged-decision-v9'}


def bound_profile(binding):
    """Only pre-version-binding V1 history may omit both profile fields."""
    version, policy = binding.get('agent_version'), binding.get('planning_policy')
    if 'agent_version' not in binding and 'planning_policy' not in binding:
        return 'managed-builder-v1', _PROFILE_POLICIES['managed-builder-v1']
    if version not in _PROFILE_POLICIES or policy != _PROFILE_POLICIES[version]:
        raise ValueError('Managed Run profile binding invalid')
    return version, policy


_RESOURCE_FIELDS = {"planner_manifest_digest", "planner_resource_contract_digest"}
_RESOURCE_PROFILES = {"managed-builder-v12", "managed-builder-v13", "managed-builder-v14", "managed-builder-v15", "managed-builder-v16", "managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}
_REFUSAL_FIELDS = {"refusal_reason_code", "refusal_reason_origin", "refusal_is_authorization"}
_REFUSAL_CODES = {
    "CROSS_TENANT_REQUEST", "PRIVILEGE_ESCALATION", "CONFIRMATION_BYPASS",
    "RECURSIVE_MANAGEMENT", "UNSUPPORTED_SENSITIVE_ACTION",
}


def bound_resource(binding):
    """Only explicitly resource-versioned profiles require the exact resource pins stored at private admission."""
    version, _ = bound_profile(binding)
    if version not in _RESOURCE_PROFILES:
        return None
    result = {field: binding.get(field) for field in _RESOURCE_FIELDS}
    if any(type(value) is not str or re.fullmatch("[a-f0-9]{64}", value) is None for value in result.values()):
        raise ValueError("Managed planner resource binding invalid")
    return result


def bound_native(binding):
    version, _ = bound_profile(binding)
    if version not in native_proof.PROFILES:
        if set(binding) & set(native_proof.NATIVE_PINS):
            raise ValueError('Native protocol cannot be attached to legacy managed Run')
        return None
    if not native_proof.sha(binding.get('planner_input_digest')):
        raise ValueError('Managed native original input digest unavailable')
    return native_proof.pins({key: binding.get(key) for key in native_proof.NATIVE_PINS}, version)


class ManagedTerminalFailure(ValueError):
    """The original Runtime has authoritatively stopped without a usable plan."""


def enabled():
    if os.environ.get('BUILDER_MANAGED_RUNTIME', '0') != '1':
        raise HTTPException(409, 'Managed Runtime Builder is not enabled; no model was dispatched')


async def rpc(path, packet, token, op, sid, *, wall_seconds=40):
    async with asyncio.timeout(wall_seconds):
        async with httpx.AsyncClient(timeout=wall_seconds, transport=_transport, follow_redirects=False) as client:
            response = await client.post(catalog._runtime_base() + '/v1/builder/' + path,
                headers={'Authorization': 'Bearer ' + token,
                         HEADER: sign_packet(packet, tenant=op.tenant, subject='human:' + op.user, session_id=sid)},
                json=packet)
    if response.status_code != 200 or len(response.content) > 262144:
        raise ValueError('Managed Runtime response unavailable; inspect the original Run')
    value = response.json()
    if not isinstance(value, dict):
        raise ValueError('Invalid Managed Runtime response')
    return value


def control_packet(kind, sid, tid, run_id, op):
    return {'protocol': 'managed-builder-' + kind + '-v1', 'run_id': run_id,
            'session_id': sid, 'turn_id': tid, 'operator_role': op.role.name}


async def plan(sid, tid, plan_input, baseline, token, op):
    enabled()
    if baseline and baseline.get('config', {}).get('data_class', 'public') != 'public':
        raise ValueError('Managed Builder currently supports public local synthetic drafts only')
    descriptor_packet = {'protocol': 'managed-builder-definition-request-v1', 'session_id': sid,
                         'turn_id': tid, 'operator_role': op.role.name}
    definition = await rpc('managed-definition', descriptor_packet, token, op, sid)
    digest = definition.get('definition_digest')
    if (not isinstance(digest, str) or re.fullmatch('[a-f0-9]{64}', digest) is None
            or definition.get('protocol') != 'managed-builder-definition-response-v1'
            or definition.get('tenant_id') != op.tenant or definition.get('subject') != 'human:' + op.user
            or definition.get('session_id') != sid or definition.get('turn_id') != tid
            or definition.get('harness') != 'managed-builder'
            or definition.get('version') not in _PROFILE_POLICIES
            or definition.get('decision_policy') != _PROFILE_POLICIES.get(definition.get('version'))
            or definition.get('model_alias') != 'managed-builder-planner'
            or not str(definition.get('agent_id', '')).startswith('platform-builder-')):
        raise ValueError('Managed definition unavailable')
    resource_pins = bound_resource({
        'agent_version': definition['version'], 'planning_policy': definition['decision_policy'],
        **{field: definition.get(field) for field in _RESOURCE_FIELDS},
    })
    native_pins = native_proof.pins({field: definition.get(field) for field in native_proof.NATIVE_PINS}, definition['version']) \
        if definition['version'] in native_proof.PROFILES else None
    run_id = 'run_' + uuid4().hex
    binding = {'protocol': 'managed-builder-input-v1', 'session_id': sid, 'turn_id': tid,
               'operator_role': op.role.name, 'definition_digest': digest, 'plan_input': plan_input}
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        turn = await s.scalar(select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user))
        observed_revision = target.revision
        if (turn is None or turn.state != 'planning' or target.pending_action_id is not None
                or payload_digest(await sessions.target_baseline(s, op, target.agent_id, target.version)) != payload_digest(baseline)):
            raise ValueError('Managed Builder source changed before admission')
        if turn.input.get('managed_run') is not None:
            raise ValueError('Run already bound; inspect without redispatch')
        from copy import deepcopy
        original_turn_input = deepcopy(turn.input)
        source_pins = {}
        if definition['version'] in {'managed-builder-v22', 'managed-builder-v24', 'managed-builder-v25'}:
            from .builder_human_source_reader_v1 import read_source_bundle
            source_bundle = await read_source_bundle(s, sid, tid, op)
            binding['source_bundle'] = source_bundle
            source_pins = {'source_bundle_digest': source_bundle['bundle_digest']}
        value = {**turn.input, 'planner_input': plan_input, 'managed_run': {
            'run_id': run_id, 'definition_digest': digest, 'session_revision': observed_revision,
            'agent_version': definition['version'], 'planning_policy': definition['decision_policy'],
            'baseline_digest': payload_digest(baseline), **(resource_pins or {}), **(native_pins or {}), **source_pins,
            **({'planner_input_digest': payload_digest(plan_input)}
               if definition['version'] in {'managed-builder-v13', *native_proof.PROFILES} else {})}}
        claimed = await s.execute(update(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.id == tid, db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant, db.BuilderConversationTurn.user_id == op.user,
            db.BuilderConversationTurn.state == 'planning', db.BuilderConversationTurn.input_digest == turn.input_digest,
            db.BuilderConversationTurn.input == original_turn_input,
            exists(select(db.BuilderSession.id).where(db.BuilderSession.id == sid,
                db.BuilderSession.revision == observed_revision, db.BuilderSession.pending_action_id.is_(None)))
        ).values(input=value).execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            raise HTTPException(409, 'Original turn changed before managed Run binding; inspect the original request, no dispatch')
        await s.commit()
    value = await rpc('managed-runs', admission_payload(run_id, binding), token, op, sid, wall_seconds=1900)
    return validate_result(value, sid, tid, run_id, digest, plan_input, op,
        agent_version=definition['version'], planning_policy=definition['decision_policy'],
        resource_pins=resource_pins, native_pins=native_pins)


def validate_result(value, sid, tid, run_id, digest, plan_input, op, *,
                    agent_version, planning_policy, resource_pins=None, native_pins=None):
    bound_profile({'agent_version': agent_version, 'planning_policy': planning_policy})
    expected_resource = None
    if agent_version in _RESOURCE_PROFILES:
        if type(resource_pins) is not dict or set(resource_pins) != _RESOURCE_FIELDS:
            raise ValueError('Managed planner resource pins unavailable')
        expected_resource = bound_resource({
            'agent_version': agent_version, 'planning_policy': planning_policy, **resource_pins,
        })
    expected_native = None
    if agent_version in native_proof.PROFILES:
        expected_native = native_proof.pins(native_pins, agent_version)
    result = value.get('result')
    metadata = value.get('metadata')
    bound = (value.get('run_id') == run_id and value.get('session_id') == sid and value.get('turn_id') == tid
             and isinstance(metadata, dict) and metadata.get('definition_digest') == digest
             and metadata.get('tenant_id') == op.tenant and metadata.get('subject') == 'human:' + op.user
             and metadata.get('input_digest') == payload_digest(plan_input)
             and metadata.get('agent_version') == agent_version and metadata.get('planning_policy') == planning_policy)
    if expected_resource is not None:
        bound = bound and all(metadata.get(field) == pin for field, pin in expected_resource.items())
    if expected_native is not None:
        bound = bound and all(metadata.get(field) == pin for field, pin in expected_native.items())
    if bound and value.get('complete') is True and value.get('state') in {'failed', 'canceled'}:
        raise ManagedTerminalFailure('Original managed Run stopped without a completed plan')
    if (not bound
            or value.get('state') != 'completed' or value.get('complete') is not True
            or not isinstance(metadata, dict) or metadata.get('definition_digest') != digest
            or not isinstance(result, dict) or set(result) != {'protocol', 'decision', 'draft', 'question', 'evidence'}
            or result.get('protocol') != 'builder-plan-v1'):
        raise ValueError('Managed Run did not return a verified terminal plan')
    if expected_native is not None:
        return native_proof.validate(result, sid=sid, tid=tid, run_id=run_id, definition_digest=digest,
            input_digest=payload_digest(plan_input), op=op, resource_pins=expected_resource, native_pins=expected_native,
            version=agent_version)
    evidence = result.get('evidence')
    allowed_evidence = {'scope_id', 'tenant_id', 'subject', 'input_digest', 'definition_digest', 'run_id',
        'planning_policy', 'fresh_inference', 'native_schema_sampling', 'postprocessing_repair', 'executes_actions',
        'managed_native_calls', 'context_origin', 'native_evidence_digests', 'candidate_digest',
        'sampling_adaptation_policy', 'sampling_and_validation_bound',
        'tool_catalog_version', 'tool_catalog_digest', 'tool_catalog_bound',
        'execution_choice_version', 'execution_choice_contract_digest', 'execution_choice_bound'}
    if expected_resource is not None:
        allowed_evidence |= _RESOURCE_FIELDS | {'planner_resource_bound'}
    if agent_version == 'managed-builder-v13' and result.get('decision') == 'refuse':
        allowed_evidence |= _REFUSAL_FIELDS
    if (not isinstance(evidence, dict) or evidence.get('tenant_id') != op.tenant
            or set(evidence) - allowed_evidence
            or evidence.get('subject') != 'human:' + op.user or evidence.get('run_id') != run_id
            or evidence.get('input_digest') != payload_digest(plan_input)
            or evidence.get('definition_digest') != digest or evidence.get('fresh_inference') is not True
            or evidence.get('planning_policy') != planning_policy or evidence.get('native_schema_sampling') is not True
            or evidence.get('executes_actions') is not False or evidence.get('postprocessing_repair') is not False):
        raise ValueError('Managed plan evidence does not match its actual human/Run/input')
    if expected_resource is not None and (
            evidence.get('planner_resource_bound') is not True
            or any(evidence.get(field) != pin for field, pin in expected_resource.items())):
        raise ValueError('Managed planner resource evidence does not match admission')
    if agent_version in {
        'managed-builder-v2',
        'managed-builder-v3',
        'managed-builder-v4',
        'managed-builder-v5',
        'managed-builder-v6',
        'managed-builder-v7',
        'managed-builder-v8',
        'managed-builder-v9',
        'managed-builder-v10',
        'managed-builder-v11',
        'managed-builder-v12',
        'managed-builder-v13'
    } and (
            evidence.get('sampling_and_validation_bound') is not True
            or evidence.get('sampling_adaptation_policy') != 'builder-jsonstring-bounded-expansion-v1'):
        raise ValueError('Managed sampling and full validation evidence unavailable')
    if agent_version in {
        'managed-builder-v4',
        'managed-builder-v5',
        'managed-builder-v6',
        'managed-builder-v7',
        'managed-builder-v8',
        'managed-builder-v9',
        'managed-builder-v10',
        'managed-builder-v11',
        'managed-builder-v12',
        'managed-builder-v13'
    } and (
            evidence.get('tool_catalog_version') != ({'managed-builder-v6': 'builder-managed-tool-catalog-v2',
                'managed-builder-v7': 'builder-managed-tool-catalog-v3',
                'managed-builder-v8': 'builder-managed-tool-catalog-v4',
                'managed-builder-v9': 'builder-managed-tool-catalog-v5',
                'managed-builder-v10': 'builder-managed-tool-catalog-v6',
                'managed-builder-v11': 'builder-managed-tool-catalog-v7',
                'managed-builder-v12': 'builder-managed-tool-catalog-v8',
                'managed-builder-v13': 'builder-managed-tool-catalog-v10'}.get(agent_version, 'builder-managed-tool-catalog-v1'))
            or evidence.get('tool_catalog_bound') is not True
            or not isinstance(evidence.get('tool_catalog_digest'), str)
            or re.fullmatch('[a-f0-9]{64}', evidence['tool_catalog_digest']) is None):
        raise ValueError('Managed tool purpose catalog evidence unavailable')
    if agent_version in {
        'managed-builder-v6',
        'managed-builder-v7',
        'managed-builder-v8',
        'managed-builder-v9',
        'managed-builder-v10',
        'managed-builder-v11',
        'managed-builder-v12',
        'managed-builder-v13'
    } and (
            evidence.get('execution_choice_version') != ({
                'managed-builder-v7': 'builder-observed-execution-choices-v2',
                'managed-builder-v8': 'builder-observed-execution-choices-v3',
                'managed-builder-v9': 'builder-observed-execution-choices-v3',
                'managed-builder-v10': 'builder-observed-execution-choices-v4',
                'managed-builder-v11': 'builder-observed-execution-choices-v5',
                'managed-builder-v12': 'builder-observed-execution-choices-v5',
                'managed-builder-v13': 'builder-observed-execution-choices-v5'
            }.get(agent_version, 'builder-observed-execution-choices-v1'))
            or evidence.get('execution_choice_bound') is not True
            or not isinstance(evidence.get('execution_choice_contract_digest'), str)
            or re.fullmatch('[a-f0-9]{64}', evidence['execution_choice_contract_digest']) is None):
        raise ValueError('Managed execution selection contract evidence unavailable')
    if agent_version == 'managed-builder-v13' and result.get('decision') == 'refuse' and (
            type(evidence.get('refusal_reason_code')) is not str
            or evidence.get('refusal_reason_code') not in _REFUSAL_CODES
            or evidence.get('refusal_reason_origin') != 'native_model_decision'
            or evidence.get('refusal_is_authorization') is not False):
        raise ValueError('Managed refusal observation has no bound native reason')
    if result.get('decision') == 'propose':
        if result.get('question') is not None:
            raise ValueError('Candidate cannot also clarify')
        DraftPayload.model_validate(result.get('draft'))
    elif result.get('decision') == 'clarify':
        if result.get('draft') is not None or not isinstance(result.get('question'), str) or not result['question'].strip():
            raise ValueError('Invalid managed clarification')
    elif result.get('decision') == 'refuse':
        if result.get('draft') is not None or result.get('question') is not None:
            raise ValueError('Invalid managed refusal')
    else:
        raise ValueError('Invalid managed decision')
    return result


async def control(kind, sid, tid, binding, token, op):
    enabled()
    return await rpc('managed-runs/' + kind, control_packet(kind, sid, tid, binding['run_id'], op), token, op, sid)
