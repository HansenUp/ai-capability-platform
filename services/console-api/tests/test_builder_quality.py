import json
from uuid import uuid4

import httpx
import pytest

from console_api import builder_quality as bridge


def setup(c, monkeypatch, foreign=False):
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": uuid4().hex,
         "X-AI-User-Token": "synthetic"}
    sid = c.post('/builder/sessions', headers=h, json={"agent_id": "target", "version": "1"}).json()['session']['id']
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(bridge, '_identity', identity)
    calls = []
    receipt = {"capture_id": str(uuid4()), "agent_id": "target", "source_run_id": "formal-run",
               "source_digest": "d" * 64, "preview_digest": "a" * 64}
    capture_wire = None
    def handle(request):
        nonlocal capture_wire
        calls.append((request.method, request.url.path))
        if request.url.path == '/v1/runs/formal-run':
            return httpx.Response(200, json={"run_id": "formal-run", "agent_id": "other" if foreign else "target",
                "agent_version": "1", "subject": "human:alice", "state": "completed", "last_seq": 3})
        if request.url.path.endswith('/preview'):
            return httpx.Response(200, json={"run_id": "formal-run", "source_last_seq": 3, "preview_digest": "a" * 64})
        if request.method == 'POST' and request.url.path == '/v1/quality/captures':
            capture_wire = json.loads(request.content)
        value = dict(receipt)
        if request.url.params.get('include_request_binding') == 'true':
            from console_api.builder_capture_recovery import digest
            value['request_binding'] = {'protocol': 'quality-capture-request-binding-v1',
                'request_id': capture_wire['request_id'], 'request_digest': digest(capture_wire),
                'tenant_id': h['X-Console-Tenant'], 'subject': 'human:alice', 'agent_id': 'target', 'agent_version': '1',
                'source_run_id': capture_wire['run_id'], 'source_last_seq': capture_wire['expected_last_seq'],
                'fields': capture_wire['fields']}
        return httpx.Response(200, json=value)
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(handle))
    return h, sid, calls


def test_preview_capture_and_original_receipt_use_same_target_without_automatic_repost(c, monkeypatch):
    h, sid, calls = setup(c, monkeypatch)
    base = f'/builder/sessions/{sid}/quality'
    body = {"run_id": "formal-run", "fields": ["input", "output"], "expected_last_seq": 3}
    assert c.post(base + '/captures/preview', headers=h, json=body).status_code == 200
    request_id = str(uuid4())
    confirmed = c.post(base + '/captures', headers=h, json=body | {
        "request_id": request_id, "preview_digest": "a" * 64, "consent": True})
    assert confirmed.status_code == 200, confirmed.text
    recovered = c.get(base + '/captures/by-request/' + request_id, headers=h)
    assert recovered.status_code == 200 and recovered.json() == confirmed.json()
    assert calls.count(('POST', '/v1/quality/captures')) == 1


def test_foreign_run_is_rejected_before_quality_write(c, monkeypatch):
    h, sid, calls = setup(c, monkeypatch, foreign=True)
    response = c.post(f'/builder/sessions/{sid}/quality/captures/preview', headers=h,
                     json={"run_id": "formal-run", "fields": ["input"], "expected_last_seq": 3})
    assert response.status_code == 404
    assert all(method == 'GET' for method, _ in calls)


@pytest.mark.parametrize('consent', [False, 1, 'true'])
def test_capture_consent_cannot_be_coerced(c, monkeypatch, consent):
    h, sid, calls = setup(c, monkeypatch)
    response = c.post(f'/builder/sessions/{sid}/quality/captures', headers=h, json={
        "run_id": "formal-run", "fields": ["input"], "expected_last_seq": 3,
        "request_id": str(uuid4()), "preview_digest": "a" * 64, "consent": consent})
    assert response.status_code == 422 and calls == []


def quality_flow(c, monkeypatch, compatible=True, foreign=False):
    h, sid, _ = setup(c, monkeypatch)
    did, rid, cid = str(uuid4()), str(uuid4()), str(uuid4())
    writes = []
    def handle(request):
        path = request.url.path
        if request.method == 'POST':
            writes.append((path, __import__('json').loads(request.content or b'{}')))
        if '/captures/by-request/' in path:
            value = {'capture_id': cid, 'agent_id': 'target', 'source_run_id': 'formal-run'}
        elif path == '/v1/runs/formal-run':
            value = {'run_id': 'formal-run', 'agent_id': 'target', 'agent_version': '1', 'subject': 'human:alice'}
        elif path.endswith('/compatibility'):
            value = {'dataset_id': did, 'agent_id': 'target', 'agent_version': '1', 'config_digest': 'd' * 64,
                     'compatible': compatible, 'status': 'ready' if compatible else 'recapture_required'}
        elif '/regressions' in path:
            value = {'regression_id': rid, 'binding': {'agent_id': 'target', 'agent_version': 'other' if foreign else '1',
                     'owner': 'human:alice', 'tenant_id': h['X-Console-Tenant'],
                     'dataset_id': did, 'config_digest': 'd' * 64},
                     'status': 'EXECUTING', 'publish_eligible': False}
        else:
            value = {'dataset_id': did, 'agent_id': 'target', 'owner': 'human:alice', 'revision': 1, 'capture_ids': [cid]}
        return httpx.Response(200, json=value)
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(handle))
    return h, sid, did, rid, cid, writes


def test_dataset_create_uses_verified_capture_receipts_then_regression_derives_target(c, monkeypatch):
    h, sid, did, rid, cid, writes = quality_flow(c, monkeypatch)
    base = f'/builder/sessions/{sid}/quality'
    created = c.post(base + '/datasets', headers=h, json={
        'request_id': str(uuid4()), 'name': 'Local quality', 'capture_request_ids': [str(uuid4())]})
    assert created.status_code == 200, created.text
    assert 'agent_only' in created.json()['dataset_scope']
    assert writes[0][1]['capture_ids'] == [cid] and writes[0][1]['agent_id'] == 'target'
    frozen = c.post(base + '/datasets/' + did + '/freeze', headers=h,
                    json={'request_id': str(uuid4()), 'expected_revision': 1})
    assert frozen.status_code == 200
    started = c.post(base + '/regressions', headers=h, json={
        'request_id': str(uuid4()), 'dataset_id': did, 'expected_config_digest': 'd' * 64, 'consent': True})
    assert started.status_code == 200, started.text
    assert writes[-1][1]['agent_version'] == '1'
    assert writes[-1][1]['agent_id'] == 'target'
    assert c.get(base + '/regressions/' + rid + '/report', headers=h).json()['publish_eligible'] is False


def test_incompatible_dataset_never_dispatches_regression(c, monkeypatch):
    h, sid, did, _, _, writes = quality_flow(c, monkeypatch, compatible=False)
    response = c.post(f'/builder/sessions/{sid}/quality/regressions', headers=h, json={
        'request_id': str(uuid4()), 'dataset_id': did, 'expected_config_digest': 'd' * 64, 'consent': True})
    assert response.status_code == 409 and writes == []


def test_pdp_unavailable_502_keeps_runtime_reason_code(c, monkeypatch):
    """残留 2：目录保留、PDP 不可用时 Runtime 502 带 code，Console 不得换成通用 502 文案。

    预检 ready（数据集本身兼容）后才走到 Runtime start 级准入；Runtime 拒绝 502
    `{detail, code}` 必须原样透传（此前只透传 400/401/403/404/409/422/503，502 被
    归一成 "quality source refused or unavailable" 通用文案并丢 code）。
    """
    h, sid, _ = setup(c, monkeypatch)
    did, posts = str(uuid4()), []
    def handle(request):
        path = request.url.path
        if request.method == 'POST':
            posts.append(path)
            if path == '/v1/quality/regressions':
                return httpx.Response(502, json={
                    'detail': 'UNAVAILABLE: policy decision point unavailable', 'code': 'UNAVAILABLE'})
            return httpx.Response(200, json={'dataset_id': did, 'agent_id': 'target', 'owner': 'human:alice', 'revision': 1})
        if path.endswith('/compatibility'):
            return httpx.Response(200, json={'dataset_id': did, 'agent_id': 'target', 'agent_version': '1',
                                             'config_digest': 'd' * 64, 'compatible': True, 'status': 'ready'})
        return httpx.Response(200, json={'dataset_id': did, 'agent_id': 'target', 'owner': 'human:alice', 'revision': 1})
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(handle))
    response = c.post(f'/builder/sessions/{sid}/quality/regressions', headers=h, json={
        'request_id': str(uuid4()), 'dataset_id': did, 'expected_config_digest': 'd' * 64, 'consent': True})
    assert response.status_code == 502, response.text
    assert response.json() == {'detail': 'UNAVAILABLE: policy decision point unavailable', 'code': 'UNAVAILABLE'}
    assert posts.count('/v1/quality/regressions') == 1  # 拒绝不重投


def not_ready_flow(c, monkeypatch, checked):
    h, sid, _ = setup(c, monkeypatch)
    did, dispatched = str(uuid4()), []
    def handle(request):
        path = request.url.path
        if request.method == 'POST':
            dispatched.append((path, json.loads(request.content or b'{}')))
            return httpx.Response(502, json={})
        if path.endswith('/compatibility'):
            value = {'dataset_id': did, 'agent_id': 'target', 'agent_version': '1', 'config_digest': 'd' * 64,
                     'case_count': 1, 'compatible_cases': 0, 'compatible': False}
            return httpx.Response(200, json=value | checked)
        return httpx.Response(200, json={'dataset_id': did, 'agent_id': 'target', 'owner': 'human:alice', 'revision': 1})
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(handle))
    return h, sid, did, dispatched


@pytest.mark.parametrize('checked,code', [
    ({'status': 'unavailable', 'reason_codes': ['CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE'],
      'next_action': 'resolve_unavailable'}, 'CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE'),
    ({'status': 'recapture_required', 'reason_codes': ['TOOL_SOURCE_OR_POLICY_CHANGED'],
      'next_action': 'capture_current_candidate'}, 'TOOL_SOURCE_OR_POLICY_CHANGED'),
    ({'status': 'unavailable', 'reason_codes': []}, 'CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE'),
    ({'status': 'recapture_required', 'reason_codes': ['not a code', None]}, 'QUALITY_DATASET_NOT_READY'),
])
def test_regression_rejection_keeps_runtime_reason_code(c, monkeypatch, checked, code):
    """撤权(unavailable)/目录漂移(drift)两态均须透传稳定 code，不得吞码或把拒绝变成功。"""
    h, sid, did, dispatched = not_ready_flow(c, monkeypatch, checked)
    response = c.post(f'/builder/sessions/{sid}/quality/regressions', headers=h, json={
        'request_id': str(uuid4()), 'dataset_id': did, 'expected_config_digest': 'd' * 64, 'consent': True})
    assert response.status_code == 409
    assert response.json() == {
        'detail': code + ': dataset not compatible; resolve or recapture before regression', 'code': code}
    assert dispatched == []


def console_rows(c, tenant):
    """该租户的 Console 审计行与最该受影响的业务行（会话 + 版本）快照。"""
    async def read():
        from sqlalchemy import select

        from console_api import db
        async with db.SessionLocal() as s:
            audits = list((await s.execute(select(db.Audit).where(db.Audit.tenant_id == tenant))).scalars())
            sessions = list((await s.execute(select(db.BuilderSession).where(db.BuilderSession.tenant_id == tenant))).scalars())
            return ([(r.action, r.actor, r.object, dict(r.detail)) for r in audits],
                    [(row.id, row.revision, row.last_regression_id, row.last_dataset_id) for row in sessions])
    return c.portal.call(read)


def test_console_precheck_denial_writes_auditable_trail(c, monkeypatch):
    """残留 1：产品**最先**拒绝的 Console 兼容预检门自身必须留痕（此前只有 Runtime start 级有）。

    断言：拒绝仍是 409 + 稳定 code、零派发、业务行零副作用，且 t_console_audit 有且仅有
    一行 stage=console_precheck 的拒绝记录（字段含 reason_code/purpose/tenant/subject/
    agent_id+version/两个摘要/zero_side_effects）。
    """
    checked = {'status': 'unavailable', 'reason_codes': ['CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE'],
               'next_action': 'resolve_unavailable', 'config_digest': 'c' * 64, 'snapshot_digest': 'e' * 64}
    h, sid, did, dispatched = not_ready_flow(c, monkeypatch, checked)
    tenant = h['X-Console-Tenant']
    before_audits, before_sessions = console_rows(c, tenant)
    request_id = str(uuid4())
    response = c.post(f'/builder/sessions/{sid}/quality/regressions', headers=h, json={
        'request_id': request_id, 'dataset_id': did, 'expected_config_digest': 'd' * 64, 'consent': True})
    assert response.status_code == 409
    assert response.json()['code'] == 'CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE'
    assert dispatched == []
    audits, sessions = console_rows(c, tenant)
    assert sessions == before_sessions  # 会话行零副作用
    added = audits[len(before_audits):]
    assert len(added) == 1 and len(audits) == len(before_audits) + 1
    action, actor, obj, detail = added[0]
    assert action == bridge.DENIAL_ACTION == 'quality.regression.console_precheck_denied'
    assert (actor, obj) == ('alice', 'agent:target@1')
    assert detail['protocol'] == bridge.DENIAL_PROTOCOL
    assert detail['reason_code'] == detail['reason_codes'][0] == 'CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE'
    assert detail['stage'] == 'console_precheck' and detail['purpose'] == 'regression_child'
    assert (detail['tenant_id'], detail['subject']) == (tenant, 'human:alice')
    assert (detail['agent_id'], detail['agent_version']) == ('target', '1')
    assert (detail['dataset_id'], detail['request_id']) == (did, request_id)
    assert (detail['config_digest'], detail['snapshot_digest']) == ('c' * 64, 'e' * 64)
    assert detail['catalog_digest'] is None and detail['catalog_digest_unavailable']
    assert detail['zero_side_effects'] is True and detail['zero_execution_side_effects'] is True
    assert detail['side_effects'] == 'none'
    # 产品可读：既有 /audit/search 按 action 精确筛选即返回该行（无需新端点）
    read = c.get('/audit/search', headers={**h, 'X-Console-Role': 'TENANT_ADMIN'},
                 params={'action': bridge.DENIAL_ACTION, 'object': 'agent:target@1'})
    assert read.status_code == 200, read.text
    items = read.json()['items']
    assert len(items) == 1 and items[0]['detail']['stage'] == 'console_precheck'


def test_foreign_regression_version_is_not_cancelled(c, monkeypatch):
    h, sid, _, rid, _, writes = quality_flow(c, monkeypatch, foreign=True)
    response = c.post(f'/builder/sessions/{sid}/quality/regressions/{rid}/cancel', headers=h)
    assert response.status_code == 404 and writes == []


def test_dataset_foreign_owner_is_not_frozen_even_if_agent_matches(c, monkeypatch):
    h, sid, did, _, _, _ = quality_flow(c, monkeypatch)
    calls = []
    def foreign_owner(request):
        calls.append(request.method)
        return httpx.Response(200, json={'dataset_id': did, 'agent_id': 'target', 'owner': 'human:bob'})
    monkeypatch.setattr(bridge, '_transport', httpx.MockTransport(foreign_owner))
    response = c.post(f'/builder/sessions/{sid}/quality/datasets/{did}/freeze', headers=h,
                      json={'request_id': str(uuid4()), 'expected_revision': 1})
    assert response.status_code == 404 and calls == ['GET']
