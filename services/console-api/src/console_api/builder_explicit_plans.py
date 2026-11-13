"""Compile explicit HUMAN commands into proposals, never model postprocessing.

No proposal ledger, Agent save, planner inference or target execution is
performed here. Source verification may recompute embeddings in the existing
catalog service. The caller retains its atomic proposal/human confirmation.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict

from fastapi import HTTPException, Request

from . import builder_model_profiles, builder_pending_revisions, builder_planning_context, builder_rag_candidates, builder_sessions, db
from .auth import Operator, Role
from .builder_contracts import DraftPayload, payload_digest
from .builder_explicit_commands import ExplicitCommand, ExplicitCommandError, apply_fields
from .capability_catalog import _identity, _token

WALL_SECONDS = 40
SOURCE_KINDS = {'new_draft', 'agent_baseline', 'pending_proposal'}


class TemplateUnavailable(ExplicitCommandError):
    code = 'BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE'
    message = '当前无法核验所选模板，未生成新提案、未保存或执行；请核对完整名称、模式及当前权限。'


def changed_source():
    raise HTTPException(409, {'code': 'BUILDER_PENDING_PROPOSAL_CHANGED'})


async def _checked_source(sid, op, baseline4, metadata):
    async with db.SessionLocal() as session:
        target = await builder_sessions.owned_session(session, sid, op)
        baseline = await builder_sessions.target_baseline(session, op, target.agent_id, target.version)
        if ((baseline is None) != metadata['agent_baseline_is_none']
                or payload_digest(baseline) != metadata['agent_baseline_digest']
                or target.pending_action_id != metadata['pending_action_id']):
            changed_source()
        if metadata['source_kind'] == 'pending_proposal':
            if not metadata['pending_action_id'] or not metadata['pending_action_digest']:
                changed_source()
            try:
                source = await builder_pending_revisions.prepare_pending_revision(session, sid, op,
                    action_id=metadata['pending_action_id'], action_digest=metadata['pending_action_digest'],
                    expected_revision=baseline['revision'] if baseline else 0)
            except HTTPException as exc:
                if exc.status_code == 409:
                    changed_source()
                raise
            if payload_digest(source.draft) != payload_digest(baseline4):
                changed_source()
        elif metadata['source_kind'] == 'new_draft':
            if baseline is not None or target.pending_action_id is not None or baseline4 is not None:
                changed_source()
        else:
            if baseline is None or target.pending_action_id is not None:
                changed_source()
            actual_four = {key: baseline[key] for key in ('system_prompt', 'model_alias', 'harness', 'config')}
            if payload_digest(actual_four) != payload_digest(baseline4):
                changed_source()
        return target.agent_id, target.version


async def compile_explicit(cmd: ExplicitCommand, sid: str, request: Request, op: Operator,
                           baseline4: dict | None, source_metadata: dict) -> tuple[DraftPayload, dict]:
    """Caller supplies the frozen actual/pending basis, never a model command."""
    if op.role < Role.ADMIN:
        raise HTTPException(403, 'requires ADMIN')
    if request.query_params:
        raise HTTPException(400, 'Explicit commands accept no caller scope overrides')
    if not isinstance(cmd, ExplicitCommand) or type(source_metadata) is not dict:
        raise ExplicitCommandError()
    source_kind = source_metadata.get('source_kind')
    fields = {'source_kind', 'agent_baseline_is_none', 'pending_action_id', 'pending_action_digest', 'agent_baseline_digest'}
    if (set(source_metadata) != fields or type(source_kind) is not str or source_kind not in SOURCE_KINDS
            or type(source_metadata['agent_baseline_is_none']) is not bool
            or not builder_rag_candidates.sha(source_metadata['agent_baseline_digest'])
            or (source_metadata['pending_action_id'] is None) != (source_metadata['pending_action_digest'] is None)
            or (source_metadata['pending_action_id'] is not None and (type(source_metadata['pending_action_id']) is not str
                or not builder_rag_candidates.sha(source_metadata['pending_action_digest'])))):
        raise ExplicitCommandError()
    create = cmd.kind in {'create_rag', 'create_model'}
    if create and (source_kind != 'new_draft' or baseline4 is not None):
        raise TemplateUnavailable()
    token = _token(request)
    try:
        async with asyncio.timeout(WALL_SECONDS):
            async with asyncio.timeout(5):
                await _identity(token, op)
            agent, version = await _checked_source(sid, op, baseline4, source_metadata)
            selected = {}
            if cmd.kind in {'set', 'merge'}:
                draft, changed = apply_fields(cmd, baseline4)
            elif cmd.kind == 'create_rag':
                if type(cmd.filename) is not str or not cmd.filename or cmd.mode not in {'keyword', 'neural_generation'}:
                    raise ExplicitCommandError()
                value = await builder_rag_candidates.build_candidates(
                    sid, builder_planning_context.scoped_request(request, {}), op, cmd.filename)
                observed = builder_rag_candidates.planning_observation(value, sid=sid, agent=agent, version=version, op=op)
                matches = [item for item in observed['items'] if item['profile']['document']['filename'] == cmd.filename
                           and item['profile']['mode'] == cmd.mode]
                if observed['status'] != 'verified_matches' or len(matches) != 1:
                    raise TemplateUnavailable()
                item = matches[0]
                profile = item['profile']
                draft = DraftPayload.model_validate({'system_prompt': '', **{key: profile[key] for key in (
                    'model_alias', 'harness', 'config')}})
                changed = ('system_prompt', 'model_alias', 'harness', 'config')
                selected = {'selected_profile_ref': item['profile_ref'], 'selected_mode': cmd.mode}
            elif cmd.kind == 'create_model':
                value = await builder_model_profiles.profiles(
                    sid, builder_planning_context.scoped_request(request, {}), op)
                observed = builder_planning_context.project_models(value, sid, op, agent, version)
                matches = [item for item in observed['items'] if item['profile_id'] == cmd.profile_id]
                if observed['status'] != 'verified_matches' or len(matches) != 1:
                    raise TemplateUnavailable()
                profile = matches[0]
                draft = DraftPayload.model_validate({'system_prompt': '', **{key: profile[key] for key in (
                    'model_alias', 'harness', 'config')}})
                changed = ('system_prompt', 'model_alias', 'harness', 'config')
                selected = {'selected_profile_id': profile['profile_id']}
            else:
                raise ExplicitCommandError()
            latest_agent, latest_version = await _checked_source(sid, op, baseline4, source_metadata)
            if (latest_agent, latest_version) != (agent, version):
                raise HTTPException(409, 'Explicit command target changed')
            async with asyncio.timeout(5):
                await _identity(token, op)
            evidence = {'protocol': 'builder-explicit-user-command-v1', 'origin': 'explicit_user_command',
                'fresh_inference': False, 'native_model_called': False, 'native_schema_sampling': False,
                'model_call_scope': 'planning_llm', 'planning_model_called': False,
                'source_verification_may_run_neural_models': cmd.kind == 'create_rag',
                'postprocessing_repair': False, 'executes_actions': False,
                'session_id': sid, 'tenant_id': op.tenant, 'subject': 'human:' + op.user,
                'user_id': op.user, 'agent_id': agent, 'version': version,
                'command_kind': cmd.kind, 'source_kind': source_kind, 'command_digest': payload_digest(asdict(cmd)),
                'baseline_digest': payload_digest(baseline4), 'agent_baseline_digest': source_metadata['agent_baseline_digest'],
                'draft_digest': payload_digest(draft.model_dump(mode='json')), 'changed_fields': list(changed), **selected}
            return draft, evidence
    except ExplicitCommandError:
        raise
    except HTTPException as exc:
        if exc.status_code in {401, 403, 404} or (exc.status_code == 409 and exc.detail == {'code': 'BUILDER_PENDING_PROPOSAL_CHANGED'}):
            raise
        if create:
            raise TemplateUnavailable() from None
        raise
    except (ValueError, TypeError, KeyError, RecursionError):
        if create:
            raise TemplateUnavailable() from None
        raise ExplicitCommandError() from None
    except TimeoutError:
        raise TemplateUnavailable() from None
