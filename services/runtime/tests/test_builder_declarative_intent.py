import hashlib
import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator, ValidationError
from test_builder_rag_patch_v5 import context as rag_context

from runtime.execution import builder_declarative_intent as candidate
from runtime.execution import builder_planner as planner
from runtime.rag import generative_model as model


@pytest.fixture(autouse=True)
def no_native_or_second_inference(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('pure compiler must never invoke inference')
    monkeypatch.setattr(planner, 'infer', forbidden)
    monkeypatch.setattr(planner, 'generate', forbidden)


def intent(**changes):
    value = {'decision': 'propose', 'persona': {'kind': 'keep'}, 'execution': {'kind': 'keep'},
             'harness': {'kind': 'keep'}, 'config': {'kind': 'keep'}, 'question': None}
    value.update(changes)
    return candidate.Intent.model_validate(value)


def body(*, config=None, observed=True, model_observed=True):
    manifest = model.public_manifest()
    profile = {'profile_id': 'local-standalone-generation-v1', 'model_alias': 'local-qwen', 'harness': 'mock',
               'config': {'data_class': 'public', 'tools': [], 'local_generation': {
                   'policy': 'locked-local-chat-v1', 'model_digest': manifest['manifest_digest']}}, **manifest}
    profile = {key: value for key, value in profile.items() if key in planner.ModelProfile.model_fields}
    caps = {'protocol': 'builder-planning-context-v2', 'query': 'public exhibit',
            'tools': {'status': 'verified_matches', 'items': [{'id': 'tool-id', 'name': 'public.read'}]},
            'skills': {'status': 'no_verified_matches', 'items': []},
            'resources': {'status': 'no_verified_matches', 'items': []},
            'models': {'status': 'verified_matches' if model_observed else 'no_verified_matches',
                       'items': [profile] if model_observed else []},
            'rag_profiles': rag_context(status='verified_matches' if observed else 'unavailable').model_dump(mode='json'),
            'complete': False, 'selection_is_authorization': False}
    caps['context_digest'] = hashlib.sha256(planner.canonical(caps, max_bytes=16384).encode()).hexdigest()
    return planner.PlanInput.model_validate({'message': 'public exhibit', 'baseline': {
        'system_prompt': 'original', 'model_alias': 'default-chat', 'harness': None,
        'config': config if config is not None else {'opaque': {'constructor': 'keep'}, 'tools': []}}, 'capabilities': caps})


def test_persona_selector_targets_only_persona_and_raw_intent_not_operations():
    request = body()
    before = request.model_dump(mode='json')
    selected = intent(persona={'kind': 'set', 'value': 'three public exhibit facts'})
    result, evidence = candidate.compile_intent(selected, request)
    assert result.draft.system_prompt == 'three public exhibit facts'
    assert result.draft.config == request.baseline.config
    assert request.model_dump(mode='json') == before
    assert evidence == selected.model_dump(mode='json') and 'operations' not in evidence


@pytest.mark.parametrize('kind,selector', [('verified_model', 'profile_id'), ('verified_rag', 'profile_ref')])
def test_verified_selector_preserves_opaque_extensions_and_uses_exact_template(kind, selector):
    request = body()
    value = (request.capabilities.models.items[0].profile_id if kind == 'verified_model'
             else request.capabilities.rag_profiles.items[0].profile_ref)
    result, _ = candidate.compile_intent(intent(execution={'kind': kind, selector: value},
        persona={'kind': 'set', 'value': 'exact persona'}, config={'kind': 'merge', 'value': {'x_extra': [False, 0, None]}}), request)
    assert result.draft.system_prompt == 'exact persona'
    assert result.draft.config['opaque'] == request.baseline.config['opaque']
    assert result.draft.config['x_extra'] == [False, 0, None]
    expected = (request.capabilities.models.items[0].config.model_dump(mode='json') if kind == 'verified_model'
                else request.capabilities.rag_profiles.items[0].profile['config'])
    assert all(result.draft.config[key] == value for key, value in expected.items())


@pytest.mark.parametrize('config,expected', [
    ({'kind': 'merge', 'value': {'nest': {'a': None}, 'array': [False]}},
     {'nest': {'a': None, 'b': 2}, 'array': [False], 'tools': []}),
    ({'kind': 'replace', 'value': {}}, {}),
    ({'kind': 'replace', 'value': {'only': None}}, {'only': None}),
    ({'kind': 'patch', 'operations': [{'op': 'replace', 'path': ['nest'], 'value': {}}]},
     {'nest': {}, 'array': [1, 2], 'tools': []}),
    ({'kind': 'patch', 'operations': [{'op': 'set', 'path': ['nest', 'a'], 'value': None},
                                    {'op': 'remove', 'path': ['nest', 'b']}]},
     {'nest': {'a': None}, 'array': [1, 2], 'tools': []}),
])
def test_explicit_config_semantics_null_remove_arrays_and_full_replace(config, expected):
    result, _ = candidate.compile_intent(intent(config=config), body(config={'nest': {'a': 1, 'b': 2}, 'array': [1, 2], 'tools': []}))
    assert result.draft.config == expected


@pytest.mark.parametrize('harness', [None, 'mock'])
def test_explicit_harness_null_is_not_keep(harness):
    request = body()
    request.baseline.harness = 'mock'
    result, _ = candidate.compile_intent(intent(harness={'kind': 'set', 'value': harness}), request)
    assert result.draft.harness == harness


@pytest.mark.parametrize('config', [
    {'kind': 'replace', 'value': {}},
    {'kind': 'merge', 'value': {'tools': []}},
    {'kind': 'patch', 'operations': [{'op': 'set', 'path': ['local_generation', 'policy'], 'value': 'locked-local-chat-v1'}]},
])
def test_template_rejects_overlapping_config_even_same_value(config):
    request = body()
    before = deepcopy(request.model_dump())
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(execution={'kind': 'verified_model', 'profile_id': 'local-standalone-generation-v1'},
                                        config=config), request)
    assert request.model_dump() == before


@pytest.mark.parametrize('kind', ['verified_model', 'verified_rag'])
def test_template_rejects_independent_harness(kind):
    request = body()
    selected = ({'kind': kind, 'profile_id': 'local-standalone-generation-v1'} if kind == 'verified_model'
                else {'kind': kind, 'profile_ref': request.capabilities.rag_profiles.items[0].profile_ref})
    with pytest.raises(ValueError, match='harness'):
        candidate.compile_intent(intent(execution=selected, harness={'kind': 'set', 'value': 'mock'}), request)


@pytest.mark.parametrize('config', [{'tools': ['public.read']}, {'data_class': 'confidential'},
                                  {'skills': [{'name': 'not-observed', 'version': '1'}]}])
def test_profile_does_not_clean_incompatible_original_baseline(config):
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(execution={'kind': 'verified_model', 'profile_id': 'local-standalone-generation-v1'}),
                                 body(config=config))


@pytest.mark.parametrize('config', [
    {'kind': 'merge', 'value': {'tools': ['invented']}},
    {'kind': 'merge', 'value': {'local_generation': {'policy': 'locked-local-chat-v1', 'model_digest': 'a' * 64}}},
    {'kind': 'patch', 'operations': [{'op': 'remove', 'path': ['missing']}]},
    {'kind': 'patch', 'operations': [{'op': 'set', 'path': ['list', '0'], 'value': False}]},
    {'kind': 'patch', 'operations': [{'op': 'set', 'path': ['x'], 'value': 1},
                                    {'op': 'set', 'path': ['x', 'y'], 'value': 2}]},
])
def test_guard_path_and_atomic_failures_leave_baseline_unchanged(config):
    request = body(config={'tools': [], 'list': [1, 2]})
    before = request.model_dump()
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(config=config), request)
    assert request.model_dump() == before


def test_existing_private_class_and_protected_pipeline_cannot_be_removed():
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(config={'kind': 'replace', 'value': {}}), body(config={'data_class': 'internal'}))
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(config={'kind': 'replace', 'value': {}}), body(config={'synthetic_rag': {'old': True}}))


@pytest.mark.parametrize('decision,question', [('clarify', 'Keep tool mode or choose a standalone public target?'), ('refuse', None)])
def test_nonproposal_is_read_only_and_preserves_original_semantics(decision, question):
    selected = intent(decision=decision, question=question)
    result, raw = candidate.compile_intent(selected, body())
    assert result.draft is None and raw['decision'] == decision
    with pytest.raises(ValueError):
        intent(decision=decision, question=question, persona={'kind': 'set', 'value': 'not allowed'})


def test_missing_verified_choices_remove_schema_branches_without_empty_enum():
    schema = candidate.schema(body(observed=False, model_observed=False))
    assert 'VerifiedModel' not in schema['$defs'] and 'VerifiedRag' not in schema['$defs']
    assert '"enum": []' not in json.dumps(schema)
    assert all(list(branch['properties'])[:2] == ['decision', 'execution'] for branch in schema['oneOf'])
    for name in ('PersonaSet', 'Alias', 'HarnessSet', 'ConfigPatch'):
        assert list(schema['$defs'][name]['properties'])[0] == 'kind'
    assert list(schema['$defs']['ConfigRemove']['properties'])[0] == 'op'
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(execution={'kind': 'verified_model', 'profile_id': 'local-standalone-generation-v1'}),
                                 body(model_observed=False))


def test_schema_uses_current_candidate_enum_and_parse_does_not_repair_json():
    request = body()
    schema = candidate.schema(request)
    assert schema['$defs']['VerifiedModel']['properties']['profile_id']['enum'] == ['local-standalone-generation-v1']
    assert schema['$defs']['VerifiedRag']['properties']['profile_ref']['enum'] == [request.capabilities.rag_profiles.items[0].profile_ref]
    with pytest.raises(ValueError):
        candidate.parse('{"decision":"propose","decision":"refuse"}')
    with pytest.raises(ValueError):
        candidate.parse('```json\n{}\n```')
    with pytest.raises(ValueError):
        intent(persona={'kind': 'set', 'value': False})


@pytest.mark.parametrize('path', [['__proto__'], ['constructor'], [''], ['array', '0']])
def test_path_escape_and_array_indexes_fail_without_mutation(path):
    request = body(config={'array': [1, 2], 'tools': []})
    before = request.model_dump()
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(config={'kind': 'patch', 'operations': [
            {'op': 'set', 'path': path, 'value': None}]}), request)
    assert request.model_dump() == before


def test_unobserved_ref_and_nonfinite_or_wrong_mode_are_not_repaired():
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(execution={'kind': 'verified_rag', 'profile_ref': 'f' * 64}), body())
    for config in [{'kind': 'replace', 'value': None}, {'kind': 'merge', 'value': {'x': float('nan')}},
                   {'kind': 'patch', 'operations': [{'op': 'delete', 'path': ['x']}]}]:
        with pytest.raises(ValueError):
            intent(config=config)
    with pytest.raises(ValueError):
        candidate.parse(' ' * 10001)


def test_verified_template_rejects_disjoint_new_incompatible_capability():
    with pytest.raises(ValueError):
        candidate.compile_intent(intent(execution={'kind': 'verified_model', 'profile_id': 'local-standalone-generation-v1'},
            config={'kind': 'merge', 'value': {'skills': [{'name': 'bad', 'version': '1'}]}}), body())


@pytest.mark.parametrize('selected', [
    {'persona': {'kind': 'set', 'value': 'new persona'}},
    {'harness': {'kind': 'set', 'value': None}},
    {'execution': {'kind': 'alias', 'model_alias': 'default-chat'}},
    {'config': {'kind': 'replace', 'value': {}}},
    {'execution': {'kind': 'verified_model', 'profile_id': 'local-standalone-generation-v1'}},
    {'decision': 'clarify', 'question': 'Keep tools or use a separate public standalone target?'},
    {'decision': 'refuse'},
])
def test_native_schema_and_compiler_accept_structurally_valid_decisions(selected):
    request = body()
    value = intent(**selected).model_dump(mode='json')
    generated = candidate.schema(request)
    Draft202012Validator.check_schema(generated)
    Draft202012Validator(generated).validate(value)
    candidate.compile_intent(candidate.Intent.model_validate(value), request)


@pytest.mark.parametrize('mutation', ['clarify_write', 'refuse_write', 'clarify_empty', 'clarify_whitespace',
                                    'propose_question', 'template_harness', 'all_keep', 'alias_unknown',
                                    'template_root_replace', 'empty_merge'])
def test_native_schema_excludes_illegal_combinations_before_sampling(mutation):
    request = body()
    value = intent(persona={'kind': 'set', 'value': 'new'}).model_dump(mode='json')
    if mutation in {'clarify_write', 'refuse_write'}:
        value['decision'] = 'clarify' if mutation == 'clarify_write' else 'refuse'
        value['question'] = 'Need choice?' if value['decision'] == 'clarify' else None
    elif mutation in {'clarify_empty', 'clarify_whitespace'}:
        value.update(decision='clarify', persona={'kind': 'keep'}, question='' if mutation == 'clarify_empty' else '  ')
    elif mutation == 'propose_question':
        value['question'] = 'Should not be a proposal'
    elif mutation == 'all_keep':
        value['persona'] = {'kind': 'keep'}
    elif mutation == 'alias_unknown':
        value['execution'] = {'kind': 'alias', 'model_alias': 'unlisted-supplier'}
    elif mutation == 'empty_merge':
        value.update(persona={'kind': 'keep'}, config={'kind': 'merge', 'value': {}})
    else:
        value['execution'] = {'kind': 'verified_model', 'profile_id': 'local-standalone-generation-v1'}
        if mutation == 'template_harness':
            value['harness'] = {'kind': 'set', 'value': 'mock'}
        else:
            value['config'] = {'kind': 'replace', 'value': {}}
    with pytest.raises(ValidationError):
        Draft202012Validator(candidate.schema(request)).validate(value)
    with pytest.raises(ValueError):
        candidate.compile_intent(candidate.Intent.model_validate(value), request)


def test_native_schema_rag_enum_and_missing_template_branch_are_real_constraints():
    request = body()
    value = intent(execution={'kind': 'verified_rag', 'profile_ref': request.capabilities.rag_profiles.items[0].profile_ref}).model_dump()
    Draft202012Validator(candidate.schema(request)).validate(value)
    candidate.compile_intent(candidate.Intent.model_validate(value), request)
    value['execution']['profile_ref'] = 'f' * 64
    with pytest.raises(ValidationError):
        Draft202012Validator(candidate.schema(request)).validate(value)
    with pytest.raises(ValidationError):
        Draft202012Validator(candidate.schema(body(observed=False, model_observed=False))).validate(value)
    assert len(candidate.schema(body(observed=False, model_observed=False))['oneOf']) == 6
    assert candidate.schema_template_hash() == hashlib.sha256(
        planner.canonical(candidate.schema_template(), max_bytes=100000).encode()).hexdigest()


def test_prompt_projection_preserves_all_user_history_and_baseline_json():
    request = body()
    request.message = '公开助手：保留空串、数字0和false，不删字段。'
    request.history = [planner.Message(role='user', content='original question'),
                       planner.Message(role='assistant', content='Which mode?')]
    request.baseline.config['literal_extension'] = {'null': None, 'number': 0, 'flag': False, 'array': [{}, []]}
    before = deepcopy(request.model_dump(mode='json'))
    schema_before = candidate.schema(request)
    projection = candidate.project_for_prompt(request)
    for key in ('message', 'history', 'baseline'):
        assert planner.canonical(projection[key], max_bytes=100000) == planner.canonical(before[key], max_bytes=100000)
    assert request.model_dump(mode='json') == before
    assert candidate.schema(request) == schema_before  # Actual schema derives sealed full body.
    digest = projection.pop('projection_digest')
    assert digest == hashlib.sha256(planner.canonical(projection, max_bytes=100000).encode()).hexdigest()
    projection['baseline']['config']['literal_extension']['flag'] = True
    assert request.baseline.config['literal_extension']['flag'] is False


def test_prompt_projection_shows_refs_not_server_templates_or_model_weights():
    request = body()
    projection = candidate.project_for_prompt(request)
    caps = projection['capabilities']
    assert set(caps) == {'tools', 'skills', 'resources', 'models', 'rag_profiles', 'selection_is_authorization'}
    for category in ('tools', 'skills', 'resources'):
        assert caps[category] == request.capabilities.model_dump(mode='json')[category]
    observed = caps['models']['items'][0]
    assert set(observed) == {'profile_id', 'model_id', 'revision', 'applicability'}
    assert observed['applicability']['can_apply'] is True
    assert observed['applicability']['requires'] == ['public_data', 'no_tools', 'no_incompatible_pipeline',
                                                    'no_auxiliary_capabilities']
    rag_view = caps['rag_profiles']
    assert rag_view['document']['filename'] == request.capabilities.rag_profiles.items[0].profile['document']['filename']
    assert set(rag_view['items'][0]) == {'mode', 'profile_ref', 'applicability'}
    assert rag_view['items'][0]['profile_ref'] == request.capabilities.rag_profiles.items[0].profile_ref
    text = json.dumps(caps)
    for key in ('manifest_digest', 'model_digest', 'embedding_digest', 'reranker_digest', 'context_digest',
                'local_generation', 'synthetic_rag', 'query'):
        assert '"' + key + '"' not in text
    selector = {'kind': 'verified_rag', 'profile_ref': rag_view['items'][0]['profile_ref']}
    result, _ = candidate.compile_intent(intent(execution=selector), request)
    assert result.draft.config['synthetic_rag'] == request.capabilities.rag_profiles.items[0].profile['config']['synthetic_rag']
    # A selector view cannot substitute for full pins at the compiler boundary.
    bad = request.model_dump(mode='json')
    bad['capabilities']['rag_profiles']['items'][0]['profile']['config']['synthetic_rag']['sha256'] = 'f' * 64
    with pytest.raises(ValueError):
        planner.PlanInput.model_validate(bad)


@pytest.mark.parametrize('config,reason', [({'data_class': 'internal'}, 'requires_public_configuration'),
                                       ({'tools': ['public.read']}, 'existing_tools_incompatible'),
                                       ({'draft_tools': {}}, 'existing_pipeline_incompatible'),
                                       ({'hooks': ['private-hook']}, 'existing_auxiliary_capabilities_incompatible')])
def test_prompt_applicability_uses_fixed_reasons_and_no_implicit_cleanup(config, reason):
    request = body(config=config)
    before = request.model_dump(mode='json')
    caps = candidate.project_for_prompt(request)['capabilities']
    for category in ('models', 'rag_profiles'):
        applicability = caps[category]['items'][0]['applicability']
        assert applicability['can_apply'] is False and reason in applicability['reasons']
        assert applicability['is_authorization'] is False
        assert applicability['alternatives'] == ['keep_current_configuration', 'create_separate_public_agent']
    assert request.model_dump(mode='json') == before


def test_prompt_without_context_does_not_invent_candidates_and_system_is_generic():
    request = planner.PlanInput(message='Literal public request', baseline=None, capabilities=None)
    view = candidate.project_for_prompt(request)
    assert view['capabilities'] is None and view['baseline'] is None and view['history'] == []
    assert view['protocol'] == candidate.PROMPT_PROJECTION
    assert len(candidate.SYSTEM_INSTRUCTIONS) < 1000
    assert 'profile_ref' in candidate.SYSTEM_INSTRUCTIONS and '人类' in candidate.SYSTEM_INSTRUCTIONS


def test_prompt_two_modes_one_doc_and_full_neural_pins_stay_in_sealed_compiler_body():
    full = body().model_dump(mode='json')
    observed = full['capabilities']['rag_profiles']
    first = observed['items'][0]['profile']
    first['document']['content_sha256'] = '9' * 64
    neural = deepcopy(first)
    neural.update(profile_id='local-neural-generation-v1', mode='neural_generation')
    neural['config']['synthetic_rag'].update(search={'mode': 'hybrid', 'rerank': True, 'vector_index_digest': 'b' * 64,
        'neural': {'embedding_digest': 'c' * 64, 'reranker_digest': 'd' * 64}}, generation={
        'model_digest': 'e' * 64, 'evaluation': {'model_digest': 'f' * 64, 'policy_version': 'cited-claims-nli-v1'}})
    observed['items'] = [{'profile_ref': hashlib.sha256(planner.canonical(profile).encode()).hexdigest(), 'profile': profile}
                         for profile in (first, neural)]
    observed['context_digest'] = hashlib.sha256(planner.canonical(
        {key: value for key, value in observed.items() if key != 'context_digest'}).encode()).hexdigest()
    full['capabilities']['context_digest'] = hashlib.sha256(planner.canonical(
        {key: value for key, value in full['capabilities'].items() if key != 'context_digest'}, max_bytes=16384).encode()).hexdigest()
    request = planner.PlanInput.model_validate(full)
    view = candidate.project_for_prompt(request)['capabilities']['rag_profiles']
    assert view['document']['content_sha256'] == '9' * 64
    assert [item['mode'] for item in view['items']] == ['keyword', 'neural_generation']
    selected = view['items'][1]['profile_ref']
    assert candidate.schema(request)['$defs']['VerifiedRag']['properties']['profile_ref']['enum'] == [
        item['profile_ref'] for item in observed['items']]
    result, _ = candidate.compile_intent(intent(execution={'kind': 'verified_rag', 'profile_ref': selected}), request)
    assert result.draft.config['synthetic_rag'] == neural['config']['synthetic_rag']
    assert request.model_dump(mode='json') == full


@pytest.mark.parametrize('question', ['', ' ', '\t\r\n', '\u00a0', '\u1680\u2007\u202f', '\u3000', '\x1c\x1f'])
def test_anchored_question_schema_rejects_all_whitespace_like_backend(question):
    value = intent(decision='clarify', question='real question').model_dump(mode='json')
    value['question'] = question
    with pytest.raises(ValidationError):
        Draft202012Validator(candidate.schema(body())).validate(value)
    with pytest.raises(ValueError):
        candidate.Intent.model_validate(value)


@pytest.mark.parametrize('question', ['公开模式？', '\nKeep current tools?\r\n', '\u3000选择哪一个？\u3000', 'Choose 😀?'])
def test_anchored_question_preserves_valid_unicode_and_linebreak_questions(question):
    selected = intent(decision='clarify', question=question)
    Draft202012Validator(candidate.schema(body())).validate(selected.model_dump(mode='json'))
    result, _ = candidate.compile_intent(selected, body())
    assert result.question == question
