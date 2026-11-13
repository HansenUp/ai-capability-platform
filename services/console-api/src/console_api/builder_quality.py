"""Session-target formal Run capture bridge over authoritative Runtime quality APIs."""
import asyncio
import re
from typing import Annotated, Literal
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, field_validator

from . import builder_sessions as sessions
from . import db, runtime_denials
from .auth import Operator, Role, require
from .builder_workflow import remember
from .capability_catalog import _identity, _runtime_base, _token

router = APIRouter(prefix="/builder/sessions", route_class=runtime_denials.DenialRoute)
_transport = None
CAPTURE_RPC_SECONDS = 90
CAPTURE_WALL_SECONDS = 120
CAPTURE_REPLACEMENT_WALL_SECONDS = 240
CAPTURE_SOURCE_SECONDS = 10


class Preview(sessions.StrictInput):
    run_id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    fields: list[Literal["input", "output"]] = Field(min_length=1, max_length=2)
    expected_last_seq: int = Field(ge=1, le=2000)

    @field_validator('fields')
    @classmethod
    def fields_valid(cls, value):
        if 'input' not in value or len(set(value)) != len(value):
            raise ValueError('input and unique capture fields required')
        return sorted(value)


class Confirm(Preview):
    request_id: Annotated[UUID, Field(strict=False)]
    preview_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    consent: Literal[True]

    @field_validator('consent', mode='before')
    @classmethod
    def consent_valid(cls, value):
        if value is not True:
            raise ValueError('explicit human consent required')
        return value


async def call(path, token, method='GET', body=None, *, wall_seconds=30):
    try:
        async with asyncio.timeout(wall_seconds):
            async with httpx.AsyncClient(timeout=wall_seconds, transport=_transport, follow_redirects=False) as client:
                response = await client.request(method, _runtime_base() + path,
                    headers={'Authorization': 'Bearer ' + token}, json=body)
    except (httpx.HTTPError, TimeoutError) as exc:
        raise HTTPException(502, 'quality response unknown; read the original request receipt, never auto-resubmit') from exc
    if response.status_code not in {200, 201}:
        # 统一出口：Runtime 拒绝的状态码 + {detail, code} 原样透传（含 PDP 不可用的
        # 502 UNAVAILABLE）；上游没给原因码时保留状态码但不编造 code。
        raise runtime_denials.relay(response, status_only=True,
            fallback_detail='quality source refused or unavailable; preserve original request identifier'
        ) or runtime_denials.unavailable('quality source refused or unavailable; preserve original request identifier')
    if len(response.content) > 262144:
        raise runtime_denials.unavailable('quality response exceeds budget; read original receipt')
    try:
        value = response.json()
    except ValueError as exc:
        raise runtime_denials.unavailable('quality response invalid; read original receipt') from exc
    if not isinstance(value, dict):
        raise runtime_denials.unavailable('quality response shape invalid')
    return value


async def scope(sid, request, op):
    if set(request.query_params) - {'action'} or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise HTTPException(400, 'quality scope overrides are not accepted')
    token = _token(request)
    await _identity(token, op)
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        return token, target.agent_id, target.version


async def source(sid, run_id, request, op):
    if not isinstance(run_id, str) or re.fullmatch(r'[A-Za-z0-9_-]{1,40}', run_id) is None:
        raise HTTPException(422, 'formal Run identifier invalid')
    token, agent, version = await scope(sid, request, op)
    run = await call('/v1/runs/' + run_id, token)
    if (run.get('run_id') != run_id or run.get('agent_id') != agent or run.get('agent_version') != version
            or run.get('subject') != 'human:' + op.user):
        raise HTTPException(404, 'formal Run unavailable for this session target; draft attempts are not formal quality sources')
    return token, run


@router.get('/{sid}/quality/runs/{run_id}')
async def read_run(sid: str, run_id: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    _, run = await source(sid, run_id, request, op)
    return {k: run[k] for k in ('run_id', 'state', 'agent_id', 'agent_version', 'subject', 'last_seq', 'created_at') if k in run}


async def capture_source(sid, run_id, request, op):
    try:
        async with asyncio.timeout(CAPTURE_SOURCE_SECONDS):
            return await source(sid, run_id, request, op)
    except TimeoutError:
        raise HTTPException(503, 'capture source verification timed out; preserve original request') from None


def public_capture(value):
    return {key: item for key, item in value.items() if key != 'request_binding'}


@router.post('/{sid}/quality/captures/preview')
async def preview(sid: str, body: Preview, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    try:
        async with asyncio.timeout(CAPTURE_WALL_SECONDS):
            token, _ = await capture_source(sid, body.run_id, request, op)
            value = await call('/v1/quality/captures/preview', token, 'POST', body.model_dump(mode='json'),
                               wall_seconds=CAPTURE_RPC_SECONDS)
            if value.get('run_id') != body.run_id or value.get('source_last_seq') != body.expected_last_seq:
                raise HTTPException(502, 'quality preview source mismatch')
            await capture_source(sid, body.run_id, request, op)
            return value
    except TimeoutError:
        raise HTTPException(503, 'capture preview timed out; no confirmation was dispatched') from None


@router.post('/{sid}/quality/captures')
async def capture(sid: str, body: Confirm, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    from . import builder_capture_recovery as recovery
    try:
        started = asyncio.get_running_loop().time()
        async with asyncio.timeout(CAPTURE_REPLACEMENT_WALL_SECONDS) as deadline:
            observed = await recovery.snapshot(sid, request, op)
            replacement = observed[3][recovery.FIELDS[0]] is not None and observed[3][recovery.FIELDS[3]] is not None
            wall = CAPTURE_REPLACEMENT_WALL_SECONDS if replacement else CAPTURE_WALL_SECONDS
            deadline.reschedule(started + wall)
            _, run = await capture_source(sid, body.run_id, request, op)
            outbound = body.model_dump(mode='json')
            original = {**outbound, 'agent_id': run['agent_id'], 'agent_version': run['agent_version']}
            await recovery.reserve(sid, original, request, op)
            token, current = await capture_source(sid, body.run_id, request, op)
            if (current.get('agent_id'), current.get('agent_version')) != (run['agent_id'], run['agent_version']):
                raise HTTPException(409, 'capture target changed before dispatch')
            value = await call('/v1/quality/captures?include_request_binding=true', token, 'POST', outbound,
                               wall_seconds=CAPTURE_RPC_SECONDS)
            if not await recovery.resolve(sid, body.request_id, value, request, op):
                raise HTTPException(409, 'original capture reference changed')
            return public_capture(value)
    except TimeoutError:
        raise HTTPException(503, 'capture response unknown; preserve original request, never auto-resubmit') from None


@router.get('/{sid}/quality/capture-recovery')
async def capture_recovery(sid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    from . import builder_capture_recovery as recovery
    return await recovery.read(sid, request, op)


@router.get('/{sid}/quality/captures/by-request/{request_id}')
async def receipt(sid: str, request_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    from . import builder_capture_recovery as recovery
    try:
        async with asyncio.timeout(CAPTURE_WALL_SECONDS):
            token, agent, _, ref = await recovery.snapshot(sid, request, op)
            is_original = ref[recovery.FIELDS[0]] == str(request_id)
            path = '/v1/quality/captures/by-request/' + str(request_id)
            value = await call(path + ('?include_request_binding=true' if is_original else ''), token,
                               wall_seconds=CAPTURE_RPC_SECONDS)
            run_id = value.get('source_run_id')
            if (value.get('agent_id') != agent or not isinstance(run_id, str) or not run_id.isascii()
                    or not run_id.replace('_', '').replace('-', '').isalnum()):
                raise HTTPException(404, 'capture receipt unavailable for session target')
            await capture_source(sid, run_id, request, op)
            if is_original and not await recovery.resolve(sid, request_id, value, request, op):
                raise HTTPException(409, 'original capture reference changed')
            return public_capture(value)
    except TimeoutError:
        raise HTTPException(503, 'capture recovery timed out; preserve original request') from None


class DatasetCreate(sessions.StrictInput):
    request_id: Annotated[UUID, Field(strict=False)]
    name: str = Field(min_length=1, max_length=128)
    capture_request_ids: list[Annotated[UUID, Field(strict=False)]] = Field(min_length=1, max_length=20)

    @field_validator('name')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('dataset name required')
        return value

    @field_validator('capture_request_ids')
    @classmethod
    def distinct(cls, value):
        if len(set(value)) != len(value):
            raise ValueError('duplicate capture request')
        return value


class DatasetFreeze(sessions.StrictInput):
    request_id: Annotated[UUID, Field(strict=False)]
    expected_revision: int = Field(ge=1)


class RegressionStart(sessions.StrictInput):
    request_id: Annotated[UUID, Field(strict=False)]
    dataset_id: Annotated[UUID, Field(strict=False)]
    expected_config_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    consent: Literal[True]

    @field_validator('consent', mode='before')
    @classmethod
    def consent_valid(cls, value):
        if value is not True:
            raise ValueError('explicit human regression consent required')
        return value


def dataset_bound(value, agent, op):
    if value.get('agent_id') != agent or value.get('owner') != 'human:' + op.user:
        raise HTTPException(404, 'dataset unavailable for session agent')
    return {**value, 'dataset_scope': 'agent_only; current version checked separately by compatibility'}


async def owned_dataset(sid, dataset_id, request, op):
    token, agent, version = await scope(sid, request, op)
    value = await call('/v1/quality/datasets/' + str(dataset_id), token)
    return token, agent, version, dataset_bound(value, agent, op)


@router.post('/{sid}/quality/datasets')
async def create_dataset(sid: str, body: DatasetCreate, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    token, agent, _ = await scope(sid, request, op)
    capture_ids = []
    for capture_request in body.capture_request_ids:
        value = await receipt(sid, capture_request, request, op)
        cid = value.get('capture_id')
        if not isinstance(cid, str) or not cid or len(cid) > 64:
            raise HTTPException(502, 'capture reference invalid; no dataset created')
        capture_ids.append(cid)
    if len(set(capture_ids)) != len(capture_ids):
        raise HTTPException(409, 'different requests resolve to duplicate captures')
    value = await call('/v1/quality/datasets', token, 'POST', {
        'request_id': str(body.request_id), 'agent_id': agent, 'name': body.name, 'capture_ids': capture_ids})
    result = dataset_bound(value, agent, op)
    await remember(sid, op, 'dataset', result['dataset_id'])
    return result


@router.get('/{sid}/quality/datasets/requests/{request_id}')
async def dataset_receipt(sid: str, request_id: UUID, request: Request, action: Literal['create', 'freeze'],
                          op: Operator = Depends(require(Role.ADMIN))):
    token, agent, _ = await scope(sid, request, op)
    path = '/v1/quality/datasets/requests/' + str(request_id) + '?' + urlencode({'action': action})
    return dataset_bound(await call(path, token), agent, op)


@router.get('/{sid}/quality/datasets/{dataset_id}')
async def read_dataset(sid: str, dataset_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    return (await owned_dataset(sid, dataset_id, request, op))[3]


@router.get('/{sid}/quality/datasets/{dataset_id}/compatibility')
async def compatibility(sid: str, dataset_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    token, agent, version, _ = await owned_dataset(sid, dataset_id, request, op)
    value = await call('/v1/quality/datasets/' + str(dataset_id) + '/compatibility?' + urlencode({'agent_version': version}), token)
    if value.get('agent_id') != agent or value.get('agent_version') != version or value.get('dataset_id') != str(dataset_id):
        raise HTTPException(502, 'dataset compatibility binding invalid')
    return value


@router.post('/{sid}/quality/datasets/{dataset_id}/freeze')
async def freeze(sid: str, dataset_id: UUID, body: DatasetFreeze, request: Request,
                 op: Operator = Depends(require(Role.ADMIN))):
    token, agent, _, _ = await owned_dataset(sid, dataset_id, request, op)
    value = await call('/v1/quality/datasets/' + str(dataset_id) + '/freeze', token, 'POST', body.model_dump(mode='json'))
    return dataset_bound(value, agent, op)


def regression_bound(value, agent, version, op):
    binding = value.get('binding')
    if (not isinstance(binding, dict) or binding.get('agent_id') != agent or binding.get('agent_version') != version
            or binding.get('owner') != 'human:' + op.user or binding.get('tenant_id') != op.tenant):
        raise HTTPException(404, 'regression unavailable for current session target version')
    return value


# Runtime 兼容预检原因码（如 CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE / TOOL_SOURCE_OR_POLICY_CHANGED）原样透传：
# DenialRoute 会把 Denial 渲染为 {detail, code}。非 ready 预检在调用 Runtime 回归之前
# 就拒绝（产品最早、最严格的一道门），因此这条路径必须**自己**留下可审计记录：
# Runtime 的 admission-denials 端点只覆盖 Runtime 准入，覆盖不到 Console 预检门。
_REASON_CODE = re.compile(r'[A-Z][A-Z0-9_]{1,63}')
SOURCE_UNAVAILABLE = 'CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE'
DATASET_NOT_READY = 'QUALITY_DATASET_NOT_READY'
# Console 侧准入拒绝留痕（复用既有 t_console_audit，无迁移）：action 可经 /audit/search?action= 筛选。
DENIAL_ACTION = 'quality.regression.console_precheck_denied'
DENIAL_PROTOCOL = 'quality-admission-denied-v1'


def precheck_code(checked):
    """非 ready 预检的稳定原因码：只透传 Runtime 已声明的码，不猜测更细原因。"""
    codes = [code for code in checked.get('reason_codes') or [] if type(code) is str and _REASON_CODE.fullmatch(code)]
    if codes:
        return codes[0]
    return SOURCE_UNAVAILABLE if checked.get('status') == 'unavailable' else DATASET_NOT_READY


async def record_precheck_denial(sid, agent, version, op, body, checked, code):
    """把 Console 预检拒绝写入 t_console_audit（唯一写入，业务行零副作用）。

    字段口径与 Runtime 的 `quality.regression.admission_denied` 对齐，`stage` 用
    ``console_precheck`` 明确区分"Console 最早拒绝"与 Runtime ``start``/``child`` 拒绝；
    得不到的摘要如实写 null，不伪造。``_resource`` 让 ADMIN（非租户管理员）也能按
    Agent 归属读到该行（与 main._audit 同构）。
    """
    detail = {
        'protocol': DENIAL_PROTOCOL,
        'reason_code': code,
        'stage': 'console_precheck',
        'purpose': 'regression_child',
        'tenant_id': op.tenant,
        'subject': 'human:' + op.user,
        'agent_id': agent,
        'agent_version': version,
        'session_id': sid,
        'dataset_id': str(body.dataset_id),
        'request_id': str(body.request_id),
        'compatibility_status': checked.get('status'),
        'reason_codes': [c for c in checked.get('reason_codes') or [] if isinstance(c, str)][:8],
        'next_action': checked.get('next_action'),
        'config_digest': checked.get('config_digest'),
        'snapshot_digest': checked.get('snapshot_digest'),
        'policy_digest': checked.get('policy_digest'),
        'catalog_digest': None,
        'catalog_digest_unavailable': 'Console precheck rejected before any Runtime admission receipt',
        'zero_side_effects': True,
        'zero_execution_side_effects': True,
        'side_effects': 'none',
        'source': 'console.builder_quality.start_regression',
        '_resource': {'protocol': 'console-audit-resource-v1', 'kind': 'agent', 'agent_id': agent},
    }
    async with db.SessionLocal() as session:
        session.add(db.Audit(actor=op.user, tenant_id=op.tenant, action=DENIAL_ACTION,
                             object=f'agent:{agent}@{version}', detail=detail))
        await session.commit()


async def dataset_not_ready(sid, agent, version, op, body, checked):
    """非 ready 预检：先写可审计拒绝留痕，再以 409 + 稳定 code 拒绝（零派发）。"""
    code = precheck_code(checked)
    await record_precheck_denial(sid, agent, version, op, body, checked, code)
    raise runtime_denials.Denial(
        409, code + ': dataset not compatible; resolve or recapture before regression', code)


@router.post('/{sid}/quality/regressions')
async def start_regression(sid: str, body: RegressionStart, request: Request,
                           op: Operator = Depends(require(Role.ADMIN))):
    token, agent, version = await scope(sid, request, op)
    checked = await compatibility(sid, body.dataset_id, request, op)
    if checked.get('status') != 'ready' or checked.get('compatible') is not True:
        await dataset_not_ready(sid, agent, version, op, body, checked)
    if checked.get('config_digest') != body.expected_config_digest:
        raise HTTPException(409, 'regression target digest changed; reload compatibility')
    from . import builder_regression_recovery as recovery
    outbound = {**body.model_dump(mode='json'), 'agent_id': agent, 'agent_version': version}
    try:
        await recovery.reserve(sid, outbound, request, op)
    except TimeoutError:
        raise HTTPException(503, 'regression registration timed out; read original request') from None
    token, current_agent, current_version = await scope(sid, request, op)
    if (current_agent, current_version) != (agent, version):
        raise HTTPException(409, 'quality target changed before dispatch')
    try:
        async with asyncio.timeout(35):
            value = await call('/v1/quality/regressions', token, 'POST', outbound)
    except TimeoutError:
        raise HTTPException(502, 'quality response unknown; read original request, never auto-resubmit') from None
    result = regression_bound(value, agent, version, op)
    await recovery.resolve(sid, body.request_id, result, request, op)
    await remember(sid, op, 'regression', result['regression_id'])
    return result


@router.get('/{sid}/quality/regressions/by-request/{request_id}')
async def regression_receipt(sid: str, request_id: UUID, request: Request,
                             op: Operator = Depends(require(Role.ADMIN))):
    token, agent, version = await scope(sid, request, op)
    result = regression_bound(await call('/v1/quality/regressions/by-request/' + str(request_id), token), agent, version, op)
    try:
        regression_id = str(UUID(result['regression_id']))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(502, 'regression receipt identifier invalid') from None
    if result['regression_id'] != regression_id:
        raise HTTPException(502, 'regression receipt identifier invalid')
    # Resolve the original receipt before remembering a navigation-only reference.
    # Late identity/owned-target checks must complete; this is not a new evaluation.
    _, current_agent, current_version = await scope(sid, request, op)
    if (current_agent, current_version) != (agent, version):
        raise HTTPException(409, 'quality target changed while reading original receipt')
    from . import builder_regression_recovery as recovery
    await recovery.resolve(sid, request_id, result, request, op)
    await remember(sid, op, 'regression', regression_id)
    return result


@router.get('/{sid}/quality/regressions/{regression_id}')
async def read_regression(sid: str, regression_id: UUID, request: Request,
                          op: Operator = Depends(require(Role.ADMIN))):
    token, agent, version = await scope(sid, request, op)
    return regression_bound(await call('/v1/quality/regressions/' + str(regression_id), token), agent, version, op)


@router.post('/{sid}/quality/regressions/{regression_id}/cancel')
async def cancel_regression(sid: str, regression_id: UUID, request: Request,
                            op: Operator = Depends(require(Role.ADMIN))):
    await read_regression(sid, regression_id, request, op)
    token, agent, version = await scope(sid, request, op)
    return regression_bound(await call('/v1/quality/regressions/' + str(regression_id) + '/cancel', token, 'POST'), agent, version, op)


@router.get('/{sid}/quality/regressions/{regression_id}/report')
async def report(sid: str, regression_id: UUID, request: Request,
                 op: Operator = Depends(require(Role.ADMIN))):
    await read_regression(sid, regression_id, request, op)
    token, agent, version = await scope(sid, request, op)
    return regression_bound(await call('/v1/quality/regressions/' + str(regression_id) + '/report', token), agent, version, op)


@router.get('/{sid}/quality/regressions/{regression_id}/report-applicability')
async def report_applicability(sid: str, regression_id: UUID, request: Request,
                               op: Operator = Depends(require(Role.ADMIN))):
    """Bind the current report/diagnosis envelope to the actual owned session."""
    await read_regression(sid, regression_id, request, op)
    token, agent, version = await scope(sid, request, op)
    value = await call('/v1/quality/regressions/' + str(regression_id) + '/report-applicability', token)
    required = {'protocol', 'report', 'diagnosis', 'server_source_binding', 'unavailable_reason',
                'executes_actions', 'release_authorized'}
    if (set(value) - {'source_context', 'canonical_values'} != required or value.get('protocol') != 'owned-quality-applicability-v1'
            or value.get('executes_actions') is not False or value.get('release_authorized') is not False
            or not isinstance(value.get('report'), dict)):
        raise HTTPException(502, 'quality applicability envelope invalid')
    current_report = regression_bound(value['report'], agent, version, op)
    if (current_report.get('regression_id') != str(regression_id)
            or current_report.get('report_id') != 'quality:' + str(regression_id)):
        raise HTTPException(502, 'quality applicability report identifier invalid')
    canonical_values = value.get('canonical_values')
    if canonical_values is not None and (not isinstance(canonical_values, dict)
            or set(canonical_values) != {'report', 'evaluation'}
            or any(not isinstance(text, str) or len(text.encode('utf-8')) > 524288
                   for text in canonical_values.values())):
        raise HTTPException(502, 'quality applicability canonical values invalid')
    diagnosis, binding = value['diagnosis'], value['server_source_binding']
    if diagnosis is None:
        if binding is not None or value['unavailable_reason'] is not None and (
                not isinstance(value['unavailable_reason'], str)
                or re.fullmatch(r'[A-Z0-9_]{1,80}', value['unavailable_reason']) is None):
            raise HTTPException(502, 'quality applicability unavailable scope invalid')
    elif (not isinstance(diagnosis, dict) or not isinstance(binding, dict)
          or diagnosis.get('binding') != binding or value['unavailable_reason'] is not None
          or binding.get('tenant_id') != op.tenant or binding.get('subject') != 'human:' + op.user
          or binding.get('agent_id') != agent or binding.get('agent_version') != version
          or binding.get('regression_id') != str(regression_id)
          or any(diagnosis.get(key) is not False for key in
                 ('passed', 'release_authorized', 'executes_actions', 'diagnosis_is_authorization'))):
        raise HTTPException(502, 'quality applicability diagnosis scope invalid')
    # Renew the terminal identity after the awaited remote source checks.
    await _identity(token, op)
    async with db.SessionLocal() as session:
        target = await sessions.owned_session(session, sid, op)
        if target.agent_id != agent or target.version != version:
            raise HTTPException(404, 'quality applicability session changed')
    return value
