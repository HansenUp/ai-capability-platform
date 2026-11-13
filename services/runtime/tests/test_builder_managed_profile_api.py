"""Private version migration keeps historical Runs readable, never re-executed."""
import pytest
from sqlalchemy import select
from test_builder_managed_runs_api import control, definition_body, signed, start_body
from test_builder_managed_runs_api import environment as environment

from runtime.execution import builder_managed_definition as definition
from runtime.state import db


def test_explicit_v10_admission_coexists_with_readonly_v9_history(environment, monkeypatch):
    client, _, tenant, _, _, _, calls = environment
    original = start_body(environment)
    first = client.post('/v1/builder/managed-runs', json=original, headers=signed(original, environment))
    assert first.status_code == 200, first.text
    assert first.json()['managed_run']['version'] == 'managed-builder-v1'
    assert first.json()['result']['evidence']['fresh_inference'] is False
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', 'builder-managed-tool-decision-v10')
    request = definition_body(environment)
    current = client.post('/v1/builder/managed-definition', json=request, headers=signed(request, environment))
    assert current.status_code == 200, current.text
    assert current.json()['version'] == 'managed-builder-v2'
    assert current.json()['definition_digest'] != original['binding']['definition_digest']
    inspect = control(environment, original['run_id'])
    previous = client.post('/v1/builder/managed-runs/inspect', json=inspect, headers=signed(inspect, environment))
    assert previous.status_code == 200, previous.text
    assert previous.json()['managed_run']['version'] == 'managed-builder-v1'
    assert previous.json()['metadata']['planning_policy'] == 'builder-managed-tool-decision-v9'
    assert client.post('/v1/builder/managed-runs', json=original, headers=signed(original, environment)).json()['replayed'] is True
    assert calls == [original['run_id']]
    newest = start_body(environment)
    result = client.post('/v1/builder/managed-runs', json=newest, headers=signed(newest, environment))
    assert result.status_code == 200, result.text
    assert result.json()['managed_run']['version'] == 'managed-builder-v2'
    assert result.json()['metadata']['planning_policy'] == 'builder-managed-tool-decision-v10'
    assert result.json()['result']['evidence']['fresh_inference'] is False
    assert calls == [original['run_id'], newest['run_id']]
    async def rows():
        async with db.SessionLocal() as session:
            agents = (await session.scalars(select(db.AgentVersion).where(
                db.AgentVersion.tenant_id == tenant, db.AgentVersion.agent_id == definition.derive_id(tenant)))).all()
            return [(row.version, definition.matches(row)) for row in agents]
    assert sorted(client.portal.call(rows)) == [('managed-builder-v1', True), ('managed-builder-v2', True)]


def test_six_profiles_preserve_original_history_without_redrive(environment, monkeypatch):
    client, _, tenant, _, _, _, calls = environment
    originals = []
    for policy, version in (
        ('builder-managed-tool-decision-v9', 'managed-builder-v1'),
        ('builder-managed-tool-decision-v10', 'managed-builder-v2'),
        ('builder-managed-tool-decision-v11', 'managed-builder-v3'),
        ('builder-managed-tool-decision-v12', 'managed-builder-v4'),
        ('builder-managed-tool-decision-v13', 'managed-builder-v5'),
        ('builder-managed-tool-decision-v14', 'managed-builder-v6'),
    ):
        monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY', policy)
        for packet, historical_version, historical_policy in originals:
            request = control(environment, packet['run_id'])
            old = client.post('/v1/builder/managed-runs/inspect', json=request, headers=signed(request, environment))
            assert old.status_code == 200, old.text
            assert old.json()['managed_run']['version'] == historical_version
            assert old.json()['metadata']['planning_policy'] == historical_policy
            replay = client.post('/v1/builder/managed-runs', json=packet, headers=signed(packet, environment))
            assert replay.status_code == 200 and replay.json()['replayed'] is True
            assert calls == [item[0]['run_id'] for item in originals]
        packet = start_body(environment)
        response = client.post('/v1/builder/managed-runs', json=packet, headers=signed(packet, environment))
        assert response.status_code == 200, response.text
        assert response.json()['managed_run']['version'] == version
        assert response.json()['metadata']['planning_policy'] == policy
        originals.append((packet, version, policy))
    async def rows():
        async with db.SessionLocal() as session:
            agents = (await session.scalars(select(db.AgentVersion).where(
                db.AgentVersion.tenant_id == tenant, db.AgentVersion.agent_id == definition.derive_id(tenant)))).all()
            return sorted((row.version, definition.matches(row)) for row in agents)
    assert client.portal.call(rows) == [('managed-builder-v1', True), ('managed-builder-v2', True),
        ('managed-builder-v3', True), ('managed-builder-v4', True),
        ('managed-builder-v5', True), ('managed-builder-v6', True)]


@pytest.mark.parametrize("version,module", [("managed-builder-v4", "builder_tool_decision_v12"),
    ("managed-builder-v6", "builder_tool_decision_v14")])
def test_native_catalog_and_choice_binding_is_required_for_fresh_projection(version, module):
    import json
    from copy import deepcopy
    from importlib import import_module
    from types import SimpleNamespace

    from runtime.api import builder_managed_runs as api
    from runtime.api.auth import Principal
    decision = import_module("runtime.execution." + module)
    binding = api.Binding.model_validate({'protocol': 'managed-builder-input-v1', 'session_id': 'a'*32,
        'turn_id': 'b'*32, 'operator_role': 'ADMIN', 'definition_digest': 'c'*64,
        'plan_input': {'message': 'Synthetic proof validator case', 'history': [], 'baseline': None, 'capabilities': None}})
    principal = Principal(subject='human:synthetic', tenant_id='synthetic', auth_method='user', token='synthetic')  # noqa: S106
    run = SimpleNamespace(agent_version=version, state='completed', run_id='run_'+'d'*32)
    evidence = {'fresh_inference': True, 'planning_policy': decision.POLICY, 'postprocessing_repair': False,
        **{key: 'e'*64 for key in ('input_digest', 'prompt_sha256', 'schema_sha256', 'raw_output_sha256')},
        'model_manifest_digest': decision.builder_model14.manifest()['manifest_digest'],
        'sampling_adaptation_policy': decision.SAMPLING_ADAPTATION_POLICY, 'context_origin': 'managed_run_tool_observations',
        'original_plan_input_digest': api._sha(binding.plan_input.model_dump(mode='json')),
        'sampling_schema_sha256': 'e'*64, 'validation_schema_sha256': 'f'*64,
        'tool_catalog_version': decision.TOOL_CATALOG_VERSION, 'tool_catalog_digest': decision.tool_catalog_digest()}
    if version == 'managed-builder-v6':
        evidence.update(execution_choice_version=decision.CHOICE_CONTRACT_VERSION,
            execution_choice_contract_digest=decision.choice_contract_digest(), execution_choice_digest='a'*64)
    def project(native):
        row = SimpleNamespace(type='model.response', payload={
            'text': json.dumps({'protocol': 'managed-builder-terminal-v1', 'executes_actions': False,
                'decision': 'clarify', 'question': 'Synthetic question'}),
            'managed_builder': {'protocol': 'managed-builder-model-response-v1', 'evidence': native}})
        return api._result([row], binding, run, principal)['evidence']
    assert project(evidence)['tool_catalog_bound'] is True
    for key, wrong in (('tool_catalog_version', 'unknown'), ('tool_catalog_digest', '0'*64)):
        bad = deepcopy(evidence)
        bad[key] = wrong
        assert project(bad)['tool_catalog_bound'] is False
        assert project(bad)['fresh_inference'] is False
    bad = deepcopy(evidence)
    bad.pop('tool_catalog_digest')
    assert project(bad)['tool_catalog_bound'] is False
    if version == 'managed-builder-v6':
        assert project(evidence)['execution_choice_bound'] is True
        for key, wrong in (('execution_choice_version', 'unknown'),
                ('execution_choice_contract_digest', '0'*64), ('execution_choice_digest', 'invalid')):
            bad = deepcopy(evidence)
            bad[key] = wrong
            assert project(bad)['fresh_inference'] is False
            assert project(bad)['execution_choice_bound'] is False
        for key in ('execution_choice_version', 'execution_choice_contract_digest', 'execution_choice_digest'):
            bad = deepcopy(evidence)
            bad.pop(key)
            assert project(bad)['fresh_inference'] is False


def test_finish_projects_only_last_authenticated_pure_candidate():
    import json
    from types import SimpleNamespace

    from runtime.api import builder_managed_runs as api
    from runtime.api.auth import Principal
    binding = api.Binding.model_validate({'protocol': 'managed-builder-input-v1', 'session_id': 'a'*32,
        'turn_id': 'b'*32, 'operator_role': 'ADMIN', 'definition_digest': 'c'*64,
        'plan_input': {'message': 'Synthetic repeated pure candidates', 'history': [], 'baseline': None, 'capabilities': None}})
    principal = Principal(subject='human:synthetic', tenant_id='synthetic', auth_method='user', token='synthetic')  # noqa: S106
    run = SimpleNamespace(agent_version='managed-builder-v5', state='completed', run_id='run_'+'d'*32)
    scope = {'run_id': run.run_id, 'session_id': binding.session_id, 'turn_id': binding.turn_id,
        'tenant_id': principal.tenant_id, 'subject': principal.subject, 'definition_digest': binding.definition_digest}
    candidates = [{'system_prompt': value, 'model_alias': 'default-chat', 'harness': 'mock', 'config': {'x_round': number}}
        for number, value in enumerate(('Earlier pure candidate', 'Latest pure candidate'))]
    rows = []
    def add_result(call_id, result):
        envelope = {'protocol': 'managed-builder-tool-observation-v1', **scope, 'tool_name': 'propose_intent',
            'result': result, 'result_digest': api._sha(result)}
        rows.extend([SimpleNamespace(type='tool.requested', payload={'call_id': call_id, 'tool': 'propose_intent'}),
            SimpleNamespace(type='tool.result', payload={'call_id': call_id, 'status': 'ok', 'output': envelope})])
    for number, candidate in enumerate(candidates):
        add_result(str(number)*32, {'candidate': candidate, 'candidate_digest': api._sha(candidate),
            'confirmable': False, 'executes_actions': False})
    terminal = {'protocol': 'managed-builder-terminal-v1', 'decision': 'finish', 'question': None,
        'candidate_digest': api._sha(candidates[-1]), 'executes_actions': False}
    def project():
        response = SimpleNamespace(type='model.response', payload={'text': json.dumps(terminal)})
        return api._result([*rows, response], binding, run, principal)
    value = project()
    assert value['draft'] == candidates[-1]
    assert value['evidence']['fresh_inference'] is False  # explicitly synthetic, never native qualification
    terminal['candidate_digest'] = api._sha(candidates[0])
    assert project() is None
    terminal['candidate_digest'] = api._sha(candidates[-1])
    add_result('2'*32, {'candidate_rejected': True, 'candidate': None, 'reason_code': 'BUILDER_INTENT_REJECTED',
        'confirmable': False, 'executes_actions': False})
    assert project() is None  # never fall back to an earlier valid candidate


@pytest.mark.parametrize("policy,version", [
    ("builder-managed-tool-decision-v15", "managed-builder-v7"),
    ("builder-managed-tool-decision-v16", "managed-builder-v8"),
    ("builder-managed-tool-decision-v17", "managed-builder-v9"),
    ("builder-managed-tool-decision-v18", "managed-builder-v10"),
])
def test_new_profiles_actual_signed_definition_admission(environment, monkeypatch, policy, version):
    client = environment[0]
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", policy)
    request = definition_body(environment)
    response = client.post("/v1/builder/managed-definition", json=request, headers=signed(request, environment))
    assert response.status_code == 200, response.text
    assert response.json()["version"] == version
    assert response.json()["decision_policy"] == policy
