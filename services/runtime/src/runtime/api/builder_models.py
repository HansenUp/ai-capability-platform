"""One verified local target profile, not a supplier or model permission catalog."""
import asyncio
import os

from fastapi import APIRouter, Depends, HTTPException

from runtime.api import auth, workbench
from runtime.api.auth import Principal, current_principal
from runtime.api.draft_debug import DebugRoute, DEBUG_422
from runtime.execution import local_generation
from runtime.rag import generative_model
from runtime.state.db import AgentVersion

router = APIRouter(prefix='/v1/builder', route_class=DebugRoute, responses={422: DEBUG_422})


def verified_profiles():
    catalog = generative_model.model_catalog()
    metadata = {k: catalog[k] for k in ('model_id', 'revision', 'manifest_digest')}
    if catalog.get('available') is not True:
        return metadata, []
    config = {'data_class': 'public', 'tools': [], 'local_generation': {
        'policy': local_generation.POLICY, 'model_digest': catalog['manifest_digest']}}
    candidate = AgentVersion(tenant_id='profile-verification', agent_id='profile-verification', version='1',
                             harness='mock', model_alias='local-qwen', system_prompt='Local assistant', config=config)
    local_generation.validate(candidate)
    return metadata, [{'profile_id': 'local-standalone-generation-v1', 'model_alias': 'local-qwen',
                       'harness': 'mock', 'config': config,
                       'incompatible_features': ['tools', 'RAG', 'skills', 'hooks', 'discovery', 'summaries',
                                                 'user_input', 'resource_mounts', 'model_versions'],
                       'scope': 'locked local standalone generation; not the Builder planning model'}]


@router.get('/model-profiles')
async def profiles(principal: Principal = Depends(current_principal)):
    scope_id = workbench.user_scope(principal)
    if not principal.subject.startswith('human:') or (principal.actor is not None and (
        not isinstance(principal.client_id, str) or not principal.client_id or principal.actor != 'app:' + principal.client_id)):
        raise HTTPException(403, 'current signed human required')
    if os.environ.get('RUNTIME_LOCAL_GENERATION') != '1' or auth.settings.runtime_env != 'dev' or not auth.settings.auth_required:
        raise HTTPException(503, 'local target generation profile disabled')
    try:
        metadata, items = await asyncio.to_thread(verified_profiles)
    except (ValueError, OSError) as exc:
        raise HTTPException(503, 'locked target model metadata or profile verification unavailable') from exc
    return {'protocol': 'builder-model-profiles-v1', 'tenant_id': principal.tenant_id, 'subject': principal.subject,
            'scope_id': scope_id, 'available': bool(items), 'metadata': metadata, 'profiles': items,
            'complete': False, 'selection_is_execution_permission': False}
