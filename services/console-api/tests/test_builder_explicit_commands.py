"""Strict explicit user input, not inference or model output repair."""
from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest

from console_api.builder_explicit_commands import ExplicitCommand, ExplicitCommandError, apply_fields, parse_command


@pytest.mark.parametrize('text,field,value', [('/set system_prompt "逐字。"', 'system_prompt', '逐字。'),
    ('/set model_alias "local-qwen"', 'model_alias', 'local-qwen'), ('/set harness null', 'harness', None),
    ('/set config {}', 'config', {}), (' /set config {"x":null,"v":[false,0,1.0]} ', 'config', {'x': None, 'v': [False, 0, 1.0]})])
def test_set_has_exact_json_value_and_frozen_command(text, field, value):
    cmd = parse_command(text)
    assert cmd.kind == 'set' and cmd.field == field and cmd.value == value
    draft, changed = apply_fields(cmd)
    assert getattr(draft, field) == value
    with pytest.raises(FrozenInstanceError):
        cmd.field = 'other'


def test_merge_recurses_replaces_arrays_and_keeps_null_without_deletion_or_losing_opaque():
    baseline = {'system_prompt': 'old', 'model_alias': 'default-chat', 'harness': 'mock',
                'config': {'prefs': {'left': 1, 'right': True}, 'list': [1, 2], 'opaque': {'constructor': 'existing'}}}
    before = deepcopy(baseline)
    cmd = parse_command('/merge config {"prefs":{"left":null},"list":[false,0]}')
    value = cmd.value
    value['prefs']['left'] = 'local mutation'
    assert cmd.value['prefs']['left'] is None
    draft, changed = apply_fields(cmd, baseline)
    assert changed == ('config',)
    assert draft.config == {'prefs': {'left': None, 'right': True}, 'list': [False, 0], 'opaque': {'constructor': 'existing'}}
    assert baseline == before


def test_whole_config_set_is_replacement_and_unchanged_fields_are_not_model_generated():
    baseline = {'system_prompt': 'old', 'model_alias': 'default-chat', 'harness': None, 'config': {'old': 3}}
    draft, fields = apply_fields(parse_command('/set config {}'), baseline)
    assert draft.config == {} and draft.system_prompt == 'old' and fields == ('config',)
    same, fields = apply_fields(parse_command('/set harness null'), baseline)
    assert same.model_dump() == baseline and fields == ()


@pytest.mark.parametrize('text', ['ordinary request', '请把人设修改为abc', 'mention /set config {} inside text', '/help'])
def test_ordinary_noncommand_returns_none(text):
    assert parse_command(text) is None


@pytest.mark.parametrize('text', ['/set', '/set nope "x"', '/set system_prompt 1', '/set model_alias ""',
    '/set model_alias ' + '"' + 'x' * 65 + '"', '/set harness true', '/set harness ' + '"' + 'x' * 33 + '"',
    '/set config null', '/merge config []', '/create other x', '/create rag "x.txt" unknown',
    '/create rag "../x.txt" keyword', '/create rag "x.txt"keyword', '/create model id trailing',
    '/set config {"a":1,"a":2}', '/merge config {"x":{"a":1,"a":2}}',
    '/set config {"x":NaN}', '/set config {"x":1e999}', '/set config {"constructor":1}',
    '/merge config {"x":{"prototype":1}}', '/set config {"x":1} // comment',
    '/set system_prompt "x" junk', '/set config {}\n/set harness null', '/set config {bad}',
    '/create rag "x.txt" keyword junk', '/create model', '/set system_prompt "\\ud800"'])
def test_invalid_known_prefix_is_fixed_error_without_literal_echo_or_repair(text):
    with pytest.raises(ExplicitCommandError) as exc:
        parse_command(text)
    assert exc.value.code == 'BUILDER_EXPLICIT_COMMAND_INVALID'
    assert str(exc.value) == ExplicitCommandError.message and text not in str(exc.value)


def test_depth_and_byte_budgets_apply_to_new_input_not_unmodified_old_baseline():
    deep = '1'
    for _ in range(14):
        deep = '{"x":' + deep + '}'
    for text in ('/set config ' + deep, '/set system_prompt "' + '蓝' * 4000 + '"'):
        with pytest.raises(ExplicitCommandError):
            parse_command(text)
    baseline = {'system_prompt': 'existing' * 2000, 'model_alias': 'default-chat', 'harness': None,
                'config': {'opaque': {'constructor': 'old'}}}
    draft, fields = apply_fields(parse_command('/set harness "mock"'), baseline)
    assert draft.system_prompt == baseline['system_prompt'] and fields == ('harness',)


def test_create_commands_are_parsed_only_and_cannot_be_applied_as_fields():
    rag = parse_command('/create rag "名称 含空格.txt" neural_generation')
    assert rag.kind == 'create_rag' and rag.filename == '名称 含空格.txt' and rag.mode == 'neural_generation'
    model = parse_command('/create model local-standalone-generation-v1')
    assert model.kind == 'create_model' and model.profile_id == 'local-standalone-generation-v1'
    for cmd in (rag, model):
        with pytest.raises(ExplicitCommandError):
            apply_fields(cmd)


def test_directly_constructed_commands_cannot_bypass_input_validation():
    for cmd in (ExplicitCommand('set', field='config', value_json='{"x":1,"x":2}'),
                ExplicitCommand('set', field='config', value_json='{"constructor":1}'),
                ExplicitCommand('set', field='system_prompt', value_json='true')):
        with pytest.raises(ExplicitCommandError):
            apply_fields(cmd)
