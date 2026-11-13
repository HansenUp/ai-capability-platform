"""Exact, non-executable failed-plan receipts from the current Runtime request."""
import json
import re
from typing import Any

import httpx

CODES = {'BUILDER_PLAN_UNAVAILABLE', 'BUILDER_MODEL_SELECTION_INVALID', 'BUILDER_MODEL_UNAVAILABLE',
         'BUILDER_POLICY_INVALID', 'BUILDER_TOKENIZATION_FAILED', 'BUILDER_CONTEXT_EXCEEDED',
         'BUILDER_INFERENCE_INCOMPLETE', 'BUILDER_OUTPUT_SCHEMA_INVALID', 'BUILDER_PATCH_INVALID',
         'BUILDER_PATCH_CONFLICT', 'BUILDER_PROPOSAL_UNVERIFIED', 'BUILDER_INFERENCE_TIMEOUT', 'BUILDER_INFERENCE_CANCELLED'}
STAGES = {'unknown', 'model_verification', 'policy_validation', 'tokenization', 'context_budget',
          'inference', 'output_schema', 'patch_compile', 'capability_guard'}
MODELS = {'legacy-0.5b', 'qwen2.5-7b', 'qwen2.5-14b'}
POLICIES = {'full-snapshot-v1', 'builder-typed-patch-v1', 'builder-typed-patch-v2',
            'builder-typed-patch-v3', 'builder-typed-patch-v4', 'builder-typed-patch-v5',
            'builder-declarative-intent-v6', 'builder-declarative-intent-v7', 'builder-declarative-intent-v8'}
HASHES = {'model_manifest_digest', 'prompt_sha256', 'schema_sha256', 'raw_output_sha256'}
OUTER = {'protocol', 'scope_id', 'tenant_id', 'subject', 'context_origin', 'context_session_id', 'rejected'}
INNER = {'protocol', 'state', 'decision', 'confirmable', 'executes_actions', 'code', 'failure_stage', 'input_digest',
         'model_selection', 'planning_policy', 'usage'} | HASHES


def sha(value):
    return type(value) is str and re.fullmatch(r'[a-f0-9]{64}', value) is not None


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate diagnostic key')
        result[key] = value
    return result


def parse_rejection_evidence(reply: httpx.Response | None, *, input_digest: str, tenant: str,
                             subject: str, session_id: str, code: str) -> dict[str, Any] | None:
    """Reject the entire block on any unknown field, action, type or binding.

    scope_id has the existing success-receipt boundary: format only. Runtime
    constructs it from the verified JWT; Console does not claim value equality
    against scope metadata it does not possess. This never authorizes a ledger.
    """
    if reply is None or reply.status_code != 503 or len(reply.content) > 8192 or type(code) is not str or code not in CODES:
        return None
    try:
        body = json.loads(reply.content, object_pairs_hook=unique)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return None
    if type(body) is not dict or set(body) != {'detail'}:
        return None
    detail = body['detail']
    if (type(detail) is not dict or set(detail) != {'code', 'message', 'failure_evidence'}
            or detail['code'] != code or type(detail['message']) is not str or len(detail['message']) > 256):
        return None
    value = detail['failure_evidence']
    if (type(value) is not dict or set(value) != OUTER or value['protocol'] != 'builder-rejected-plan-response-v1'
            or not sha(value['scope_id']) or value['tenant_id'] != tenant or value['subject'] != subject
            or value['context_origin'] != 'console_signed_snapshot' or value['context_session_id'] != session_id):
        return None
    rejected = value['rejected']
    if (type(rejected) is not dict or set(rejected) != INNER
            or rejected['protocol'] != 'builder-rejected-plan-evidence-v1' or rejected['state'] != 'failed'
            or rejected['decision'] != 'unavailable' or rejected['confirmable'] is not False
            or rejected['executes_actions'] is not False or rejected['code'] != code
            or type(rejected['failure_stage']) is not str or rejected['failure_stage'] not in STAGES
            or not sha(input_digest) or rejected['input_digest'] != input_digest):
        return None
    if any(rejected[key] is not None and not sha(rejected[key]) for key in HASHES):
        return None
    if code in {'BUILDER_INFERENCE_TIMEOUT', 'BUILDER_INFERENCE_CANCELLED'} and rejected['failure_stage'] != 'inference':
        return None
    for key, allowed in [('model_selection', MODELS), ('planning_policy', POLICIES)]:
        if rejected[key] is not None and (type(rejected[key]) is not str or rejected[key] not in allowed):
            return None
    usage = rejected['usage']
    if type(usage) is not dict or set(usage) != {'input_tokens', 'output_tokens'}:
        return None
    if any(value is not None and (type(value) is not int or not 0 <= value <= 1000000) for value in usage.values()):
        return None
    return value
