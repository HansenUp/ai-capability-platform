from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from runtime.api import builder_models as api
from runtime.api.auth import Principal, current_principal
from runtime.state.db import AgentVersion


def app_for(principal):
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[current_principal] = lambda: principal
    return app


def profile(monkeypatch, available=True):
    monkeypatch.setenv('RUNTIME_LOCAL_GENERATION', '1')
    monkeypatch.setattr(api.auth, 'settings', replace(api.auth.settings, runtime_env='dev', auth_required=True))
    catalog = {'model_id': 'locked-local', 'revision': 'b' * 40, 'manifest_digest': 'a' * 64,
               'available': available, 'files': {'private-path': {}}, 'executable': '/private/engine'}
    monkeypatch.setattr(api.generative_model, 'model_catalog', lambda: catalog)
    seen = []
    def validate(candidate):
        seen.append(candidate)
        return catalog
    monkeypatch.setattr(api.local_generation, 'validate', validate)
    return seen


def test_only_verified_target_template_is_exposed_without_asset_paths(monkeypatch):
    seen = profile(monkeypatch)
    principal = Principal(subject='human:alice', tenant_id='one', auth_method='user', token='synthetic')
    with TestClient(app_for(principal)) as c:
        response = c.get('/v1/builder/model-profiles')
    assert response.status_code == 200
    value = response.json()
    assert value['available'] is True and len(value['profiles']) == 1
    assert seen[0].config['local_generation']['model_digest'] == 'a' * 64
    assert value['profiles'][0]['model_alias'] == 'local-qwen'
    assert 'private-path' not in response.text and '/private/engine' not in response.text


def test_missing_weights_never_offer_a_target_profile(monkeypatch):
    seen = profile(monkeypatch, False)
    metadata, profiles = api.verified_profiles()
    assert profiles == [] and seen == []


@pytest.mark.parametrize('subject,method', [('agent:builder', 'user'), ('human:alice', 'service')])
def test_nonhuman_or_service_identity_is_refused(monkeypatch, subject, method):
    profile(monkeypatch)
    principal = Principal(subject=subject, auth_method=method, token='synthetic')
    with TestClient(app_for(principal)) as c:
        assert c.get('/v1/builder/model-profiles').status_code == 403


def test_disabled_profile_refuses_before_asset_verification(monkeypatch):
    seen = profile(monkeypatch)
    monkeypatch.delenv('RUNTIME_LOCAL_GENERATION')
    principal = Principal(subject='human:alice', auth_method='user', token='synthetic')
    with TestClient(app_for(principal)) as c:
        assert c.get('/v1/builder/model-profiles').status_code == 503
    assert seen == []
