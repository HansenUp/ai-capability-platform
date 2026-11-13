"""Actual descriptor route and signed JWT; no live service, model or candidate."""

import dataclasses
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime import config as runtime_config
from runtime.api import auth
from runtime.api import builder_managed_runs as api
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.quality import tool_evidence


@pytest.fixture
def descriptor(monkeypatch):
    provider = IdP()
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings,
            auth_required=True,
            runtime_env="dev",
            jwks_url=JWKS_URL,
            jwt_issuer=ISSUER,
            jwt_audience=AUDIENCE,
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
    monkeypatch.setattr(runtime_config, "settings", dataclasses.replace(runtime_config.settings, tool_dispatch="local"))

    def forbidden(*args, **kwargs):
        raise AssertionError("Descriptor must not generate, verify models, create definitions or Runs")

    monkeypatch.setattr(api.runner, "drive", forbidden)
    monkeypatch.setattr(api.definition, "definition_digest", forbidden)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        yield client, provider, bearer(provider.token({"sub": "alice", "tenant": "synthetic"}))
    auth.set_transport_for_tests(None)


def test_signed_current_descriptor_is_exact_registry_rules_readiness_not_candidate_qualification(descriptor):
    client, _, headers = descriptor
    response = client.get("/v1/builder/tool-profiles", headers=headers)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["protocol"] == "builder-current-runtime-tool-profile-v1"
    assert value["tenant_id"] == "synthetic" and value["subject"] == "human:alice"
    assert value["profile_id"] == tool_evidence.POLICY
    assert value["rules"] == tool_evidence.RULES
    assert value["rules_digest"] == api._sha(tool_evidence.RULES)
    assert value["tools"] == [LOCAL_TOOLS[n].model_dump(mode="json") for n in sorted(tool_evidence.ALLOWED)]
    assert value["quality_profile_available"] is True
    assert not {"candidate", "candidate_digest", "model_free", "run_id", "source_bundle", "token", "prompt"} & set(value)
    assert set(value) == {"protocol", "tenant_id", "subject", "profile_id", "rules", "rules_digest", "tools", "quality_profile_available"}


def test_unsigned_or_service_identity_never_gets_human_descriptor(descriptor):
    client, provider, _ = descriptor
    assert client.get("/v1/builder/tool-profiles").status_code == 401
    service = bearer(provider.token({"sub": "service", "tenant": "synthetic", "client_id": "console-api"}))
    assert client.get("/v1/builder/tool-profiles", headers=service).status_code == 403


def test_foreign_human_descriptor_scope_is_own_current_identity_not_cached_alice(descriptor):
    client, provider, _ = descriptor
    response = client.get("/v1/builder/tool-profiles", headers=bearer(provider.token({"sub": "bob", "tenant": "other"})))
    assert response.status_code == 200
    assert response.json()["tenant_id"] == "other" and response.json()["subject"] == "human:bob"


def test_non_dev_descriptor_fails_closed(descriptor, monkeypatch):
    client, _, headers = descriptor
    monkeypatch.setattr(auth, "settings", dataclasses.replace(auth.settings, runtime_env="prod"))
    assert client.get("/v1/builder/tool-profiles", headers=headers).status_code == 503


def test_disabled_auth_cannot_be_used_as_human_descriptor_access(descriptor, monkeypatch):
    client, _, headers = descriptor
    monkeypatch.setattr(auth, "settings", dataclasses.replace(auth.settings, auth_required=False))
    # current_principal becomes dev identity; it is not an authenticated human.
    assert client.get("/v1/builder/tool-profiles", headers=headers).status_code == 403


@pytest.mark.parametrize("change", ["disabled", "remote_dispatch", "not_sqlite"])
def test_readiness_requires_exact_optin_local_sqlite_without_changing_registry(descriptor, monkeypatch, change):
    client, _, headers = descriptor
    if change == "disabled":
        monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "0")
    elif change == "remote_dispatch":
        monkeypatch.setattr(runtime_config, "settings", dataclasses.replace(runtime_config.settings, tool_dispatch="gateway"))
    else:
        # Readiness inspects backend metadata only; no SQL or database created.
        monkeypatch.setattr(api.db, "engine", SimpleNamespace(url=SimpleNamespace(get_backend_name=lambda: "mysql")))
    response = client.get("/v1/builder/tool-profiles", headers=headers)
    assert response.status_code == 200
    assert response.json()["quality_profile_available"] is False
    assert response.json()["rules_digest"] == api._sha(tool_evidence.RULES)
