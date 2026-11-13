"""Unwired declarative intent candidate. Pure compilation, never model repair.

The returned model_intent is the original validated semantic response, not raw
path operations. Internal writes derive only from explicitly selected fields.
No inference, catalog IO, permission grants, saving or automatic retries occur.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from runtime.execution import builder_patch as patch
from runtime.execution import builder_planner as planner
from runtime.execution import builder_rag_candidates as rag_candidates
from runtime.execution import builder_rag_patch_v5 as rag

PROMPT_PROJECTION = 'builder-declarative-prompt-view-v1'
# Explicit Unicode whitespace set used by str.strip(), without unsupported
# unanchored patterns or regex shorthand escapes in the pinned converter.
QUESTION_PATTERN = (
    r'^([^\u000a\u000d]|[\u000a\u000d])*'
    r'[^\u0009-\u000d\u001c-\u001f\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]'
    r'([^\u000a\u000d]|[\u000a\u000d])*$'
)
SYSTEM_INSTRUCTIONS = (
    '只返回符合本次Schema的声明式意图JSON。persona仅表示system_prompt；execution仅选择keep、'
    'alias或当前目录的verified_model/profile_id、verified_rag/profile_ref，不抄模板内部参数。'
    'harness是独立执行器字段，选模板时必须keep。config只表示配置：keep保留，merge递归合并，'
    'replace整体替换对象，patch显式操作配置相对路径；数组整体替换，null是字面值，只有remove删除。'
    '未要求修改的内容保持keep，不把人设写进config。literal字符串逐字保留。'
    'can_apply仅表示当前配置结构兼容，不是授权；不兼容时澄清保留现配置或另建公开独立Agent，'
    '不得默删工具、降分级或声称新增模型/授权。clarify/refuse所有字段keep。'
    '所有提案仍需人类明确确认；你不保存、执行、审批或发布。'
)


class Keep(patch.Strict):
    kind: Literal['keep']


class PersonaSet(patch.Strict):
    kind: Literal['set']
    value: str = Field(max_length=20000)


class Alias(patch.Strict):
    kind: Literal['alias']
    model_alias: str = Field(min_length=1, max_length=256)


class VerifiedModel(patch.Strict):
    kind: Literal['verified_model']
    profile_id: str = Field(min_length=1, max_length=128)


class VerifiedRag(patch.Strict):
    kind: Literal['verified_rag']
    profile_ref: str = Field(pattern=r'^[a-f0-9]{64}$')


class HarnessSet(patch.Strict):
    kind: Literal['set']
    value: str | None = Field(max_length=128)


class ConfigMerge(patch.Strict):
    kind: Literal['merge']
    value: dict[str, Any] = Field(min_length=1)


class ConfigReplace(patch.Strict):
    kind: Literal['replace']
    value: dict[str, Any]


class ConfigSet(patch.Strict):
    op: Literal['set']
    path: list[str] = Field(min_length=1, max_length=9)
    value: Any


class ConfigRemove(patch.Strict):
    op: Literal['remove']
    path: list[str] = Field(min_length=1, max_length=9)


class ConfigValueReplace(patch.Strict):
    op: Literal['replace']
    path: list[str] = Field(min_length=1, max_length=9)
    value: Any


class ConfigPatch(patch.Strict):
    kind: Literal['patch']
    operations: list[Annotated[ConfigSet | ConfigRemove | ConfigValueReplace, Field(discriminator='op')]] = Field(
        min_length=1, max_length=16)


class Intent(patch.Strict):
    decision: Literal['propose', 'clarify', 'refuse']
    persona: Annotated[Keep | PersonaSet, Field(discriminator='kind')]
    execution: Annotated[Keep | Alias | VerifiedModel | VerifiedRag, Field(discriminator='kind')]
    harness: Annotated[Keep | HarnessSet, Field(discriminator='kind')]
    config: Annotated[Keep | ConfigMerge | ConfigReplace | ConfigPatch, Field(discriminator='kind')]
    question: str | None = Field(max_length=1000)

    @model_validator(mode='after')
    def shape(self):
        writes = any(value.kind != 'keep' for value in (self.persona, self.execution, self.harness, self.config))
        if self.decision == 'propose':
            if not writes or self.question is not None:
                raise ValueError('proposal requires explicit semantic writes and no question')
        elif writes or (self.decision == 'refuse' and self.question is not None):
            raise ValueError('non-proposal cannot write')
        elif self.decision == 'clarify' and (not self.question or not self.question.strip()):
            raise ValueError('clarification requires an actionable question')
        patch.safe_json(self.model_dump(mode='python'))
        if len(planner.canonical(self.model_dump(mode='python'), max_bytes=10000).encode()) > 10000:
            raise ValueError('intent exceeds budget')
        return self


def parse(raw: str) -> Intent:
    if type(raw) is not str or len(raw.encode()) > 10000:
        raise ValueError('bounded raw intent JSON required')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate intent key')
            result[key] = value
        return result
    return Intent.model_validate(json.loads(raw, object_pairs_hook=pairs))


def compile_intent(intent: Intent, body: planner.PlanInput) -> tuple[planner.Plan, dict]:
    """Compile explicit semantic selectors, then run the existing final guards."""
    original = intent.model_dump(mode='json')
    if intent.decision != 'propose':
        return planner.Plan.model_validate({'decision': intent.decision, 'draft': None, 'question': intent.question}), original
    operations = []
    if isinstance(intent.persona, PersonaSet):
        operations.append({'op': 'set', 'path': ['system_prompt'], 'value': intent.persona.value})
    template = isinstance(intent.execution, (VerifiedModel, VerifiedRag))
    if template and not isinstance(intent.harness, Keep):
        raise ValueError('template owns harness; independent harness must keep')
    if isinstance(intent.execution, Alias):
        operations.append({'op': 'set', 'path': ['model_alias'], 'value': intent.execution.model_alias})
    elif isinstance(intent.execution, VerifiedModel):
        operations.append({'op': 'apply_model_profile', 'profile_id': intent.execution.profile_id})
    elif isinstance(intent.execution, VerifiedRag):
        operations.append({'op': 'apply_rag_profile', 'profile_ref': intent.execution.profile_ref})
    if isinstance(intent.harness, HarnessSet):
        operations.append({'op': 'set', 'path': ['harness'], 'value': intent.harness.value})
    if isinstance(intent.config, ConfigMerge):
        # Recursive merge semantics, null is a value and arrays replace whole.
        for key, value in intent.config.value.items():
            operations.append({'op': 'set', 'path': ['config', key], 'value': value})
    elif isinstance(intent.config, ConfigReplace):
        operations.append({'op': 'replace_config', 'value': intent.config.value})
    elif isinstance(intent.config, ConfigPatch):
        for value in intent.config.operations:
            operation = value.model_dump(mode='python')
            operation['path'] = ['config', *operation['path']]
            operations.append(operation)
    if not operations:
        raise ValueError('intent contains no effective explicit write')
    baseline = body.baseline.model_dump(mode='python') if body.baseline else None
    profiles = [item.model_dump(mode='python') for item in body.capabilities.models.items] if body.capabilities else []
    semantic_plan = {'decision': 'propose', 'operations': operations, 'question': None}
    if isinstance(intent.execution, VerifiedRag):
        if not isinstance(body.capabilities, planner.CapabilitiesV5):
            raise ValueError('current verified RAG context required')
        compiled = rag.resolve(rag.PatchPlanV5.model_validate(semantic_plan), baseline,
                               body.capabilities.rag_profiles, profiles)
    else:
        compiled = patch.apply(patch.PatchPlanV4.model_validate(semantic_plan), baseline, profiles)
    plan = planner.Plan.model_validate({'decision': 'propose', 'draft': compiled, 'question': None})
    old = body.baseline.config if body.baseline else {}
    if old.get('data_class', 'public') != 'public' and compiled['config'].get('data_class', 'public') != old['data_class']:
        raise ValueError('classification downgrade requires explicit authorized flow')
    if not isinstance(intent.execution, VerifiedModel):
        if ('local_generation' in old) != ('local_generation' in compiled['config']) or (
                planner.canonical(old.get('local_generation')) != planner.canonical(compiled['config'].get('local_generation'))):
            raise ValueError('new model binding requires verified_model selector')
    checked = body
    if isinstance(intent.execution, VerifiedRag):
        checked = body.model_copy(deep=True)
        previous = checked.baseline.model_copy(deep=True) if checked.baseline else planner.Draft.model_validate(patch.DEFAULT_DRAFT)
        previous.config['synthetic_rag'] = deepcopy(compiled['config']['synthetic_rag'])
        checked.baseline = previous
    planner.validate_proposal_context(plan, checked)
    return plan, original


def schema_template() -> dict:
    """Native structural branches; request specialization only narrows choices."""
    definitions = Intent.model_json_schema()['$defs']
    def ref(name):
        return {'$ref': '#/$defs/' + name}
    def choice(*names):
        return {'oneOf': [ref(name) for name in names]}
    def branch(decision, execution, persona, harness, config):
        # Native converter follows insertion order: decision then execution.
        properties = {'decision': {'const': decision, 'type': 'string'}, 'execution': execution,
                      'persona': persona, 'harness': harness, 'config': config,
                      'question': {'type': 'string', 'minLength': 1, 'maxLength': 1000, 'pattern': QUESTION_PATTERN}
                      if decision == 'clarify' else {'type': 'null'}}
        return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}
    keep = ref('Keep')
    personas, harnesses = choice('Keep', 'PersonaSet'), choice('Keep', 'HarnessSet')
    configs = choice('Keep', 'ConfigMerge', 'ConfigReplace', 'ConfigPatch')
    branches = [
        branch('propose', ref('Alias'), personas, harnesses, configs),
        branch('propose', keep, ref('PersonaSet'), harnesses, configs),
        branch('propose', keep, keep, ref('HarnessSet'), configs),
        branch('propose', keep, keep, keep, choice('ConfigMerge', 'ConfigReplace', 'ConfigPatch')),
        branch('propose', choice('VerifiedModel', 'VerifiedRag'), personas, keep,
               choice('Keep', 'ConfigMerge', 'ConfigPatch')),
        branch('clarify', keep, keep, keep, keep),
        branch('refuse', keep, keep, keep, keep),
    ]
    return {'oneOf': branches, '$defs': definitions}


def schema_template_hash() -> str:
    return hashlib.sha256(planner.canonical(schema_template(), max_bytes=100000).encode()).hexdigest()


def schema(body: planner.PlanInput) -> dict:
    """Enums bind current verified choices; absent choices remove branches."""
    result = schema_template()
    aliases = {'default-chat', 'local-qwen'}
    if body.baseline:
        aliases.add(body.baseline.model_alias)
    result['$defs']['Alias']['properties']['model_alias']['enum'] = sorted(aliases)
    choices = []
    for name, field, values in (
        ('VerifiedModel', 'profile_id', [item.profile_id for item in body.capabilities.models.items]
         if body.capabilities and body.capabilities.models.status == 'verified_matches' else []),
        ('VerifiedRag', 'profile_ref', [item.profile_ref for item in body.capabilities.rag_profiles.items]
         if isinstance(body.capabilities, planner.CapabilitiesV5)
         and body.capabilities.rag_profiles.status == 'verified_matches' else []),
    ):
        reference = '#/$defs/' + name
        if values:
            result['$defs'][name]['properties'][field]['enum'] = values
        else:
            choices.append(reference)
            del result['$defs'][name]
    execution = result['oneOf'][4]['properties']['execution']
    execution['oneOf'] = [item for item in execution['oneOf'] if item['$ref'] not in choices]
    if not execution['oneOf']:
        del result['oneOf'][4]
    return result


def _compatibility(baseline: dict, profile: dict, *, is_rag: bool, observed=None, selected=None) -> dict:
    """Use existing pure compatibility; diagnostics are fixed predicates only."""
    config = baseline['config']
    if is_rag:
        try:
            rag_candidates.apply_observed_profile(baseline, observed, selected)
            applicable = True
        except (ValueError, TypeError, KeyError):
            applicable = False
    else:
        applicable = patch.profile_compatible(baseline, profile)
    reasons = []
    if not applicable:
        if config.get('data_class', 'public') != 'public':
            reasons.append('requires_public_configuration')
        if config.get('tools', []) != []:
            reasons.append('existing_tools_incompatible')
        if any(key in config for key in ('rag', 'retrieval_config', 'knowledge', 'retrieval', 'draft_tools',
                                         'quality_tools', 'draft_lifecycle', 'quality_governed')):
            reasons.append('existing_pipeline_incompatible')
        if any(config.get(key) for key in ('skills', 'resource_mounts', 'hooks', 'model_versions',
                                         'user_input', 'discovery', 'summaries')):
            reasons.append('existing_auxiliary_capabilities_incompatible')
        if is_rag:
            if 'local_generation' in config:
                reasons.append('existing_pipeline_incompatible')
            if baseline.get('model_alias') != 'default-chat' or baseline.get('harness') not in (None, 'mock'):
                reasons.append('existing_execution_selectors_incompatible')
            if ('synthetic_rag' in config and planner.canonical(config['synthetic_rag'])
                    != planner.canonical(profile['config']['synthetic_rag'])):
                reasons.append('existing_rag_binding_differs')
        else:
            if 'synthetic_rag' in config:
                reasons.append('existing_pipeline_incompatible')
            if 'local_generation' in config and config['local_generation'] != profile['config']['local_generation']:
                reasons.append('existing_model_binding_differs')
        if not reasons:
            reasons.append('configuration_incompatible')
    return {'can_apply': applicable, 'reasons': sorted(set(reasons)), 'is_authorization': False,
            'requires': ['public_data', 'no_tools', 'no_incompatible_pipeline', 'no_auxiliary_capabilities']
            + (['default_chat_and_mock_compatible_selectors'] if is_rag else []),
            'alternatives': [] if applicable else ['keep_current_configuration', 'create_separate_public_agent']}


def project_for_prompt(body: planner.PlanInput) -> dict:
    """Selector-only view; sealed body remains the sole HMAC/compiler input.

    No truncation or user/baseline rewriting. Projection hash is explicitly
    different from sealed input_digest; actual schemas still use schema(body).
    """
    full = body.model_dump(mode='json')
    baseline = full['baseline'] if full['baseline'] is not None else deepcopy(patch.DEFAULT_DRAFT)
    capabilities = None
    if body.capabilities:
        original = full['capabilities']
        capabilities = {key: deepcopy(original[key]) for key in ('tools', 'skills', 'resources')}
        capabilities['models'] = {'status': original['models']['status'], 'items': []}
        for profile in original['models']['items']:
            capabilities['models']['items'].append({key: profile[key] for key in ('profile_id', 'model_id', 'revision')} | {
                'applicability': _compatibility(baseline, profile, is_rag=False)})
        if isinstance(body.capabilities, planner.CapabilitiesV5):
            observed = original['rag_profiles']
            projected = {'status': observed['status'], 'document': None, 'items': []}
            for item in observed['items']:
                profile = item['profile']
                if projected['document'] is None:
                    projected['document'] = {key: profile['document'][key] for key in (
                        'filename', 'document_id', 'version', 'sha256', 'content_sha256') if key in profile['document']}
                projected['items'].append({'mode': profile['mode'], 'profile_ref': item['profile_ref'],
                    'applicability': _compatibility(baseline, profile, is_rag=True,
                                                    observed=observed['items'], selected=item['profile_ref'])})
            capabilities['rag_profiles'] = projected
        capabilities['selection_is_authorization'] = False
    result = {'protocol': PROMPT_PROJECTION, **{key: deepcopy(full[key]) for key in ('message', 'history', 'baseline')},
              'capabilities': capabilities}
    result['projection_digest'] = hashlib.sha256(planner.canonical(result, max_bytes=100000).encode()).hexdigest()
    return result
