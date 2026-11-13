"""R2 resource version contract: real signed humans, persistence, ACL and immutable bytes."""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, app_claims, bearer

from runtime.api import auth
from runtime.api import resource_mounts as resources
from runtime.state.db import Audit, SessionLocal


@pytest.fixture
def setup(client, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, IdP, str]]:
    provider = IdP()
    monkeypatch.setenv("RUNTIME_RESOURCE_MOUNTS", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    app = FastAPI()
    app.include_router(resources.router)
    with TestClient(app) as http:
        yield http, provider, "resource-" + uuid.uuid4().hex[:12]
    auth.set_transport_for_tests(None)


def headers(idp: IdP, tenant: str, subject: str = "alice", admin: bool = False, **claims) -> dict[str, str]:
    return bearer(
        idp.token({"tenant": tenant, "sub": subject, **({"realm_access": {"roles": ["platform-admin"]}} if admin else {}), **claims})
    )


def create(setup, *, kind="knowledge", content="exact referenced knowledge", **body):
    http, idp, tenant = setup
    response = http.post(
        "/admin/resource-versions",
        headers=headers(idp, tenant, "admin", True),
        json={
            "kind": kind,
            "resource_id": "source-" + uuid.uuid4().hex[:9],
            "version": "1",
            "title": "合成资源",
            "content": content,
            "subjects": ["human:alice"],
            "synthetic": True,
            **body,
        },
    )
    assert response.status_code == 201, response.text
    row = response.json()
    mount = {key: row[key] for key in ("kind", "resource_id", "version", "sha256")}
    return mount


def validate(setup, mounts, **claims):
    http, idp, tenant = setup
    return http.post("/v1/resources/validate", headers=headers(idp, tenant, **claims), json={"mounts": mounts})


def test_version_content_is_immutable_but_new_versions_are_explicit(setup):
    http, idp, tenant = setup
    mount = create(setup)
    response = http.post(
        "/admin/resource-versions",
        headers=headers(idp, tenant, "admin", True),
        json={
            **{k: mount[k] for k in ("kind", "resource_id", "version")},
            "title": "changed",
            "content": "changed",
            "subjects": ["human:alice"],
            "synthetic": True,
        },
    )
    assert response.status_code == 409
    newer = create(setup, resource_id=mount["resource_id"], version="2", content="new immutable version")
    assert newer["sha256"] != mount["sha256"]
    assert validate(setup, [mount]).status_code == 200


def test_catalog_lists_only_current_authorized_metadata_without_content_or_acl(setup):
    http, idp, tenant = setup
    mount = create(setup)
    create(setup, subjects=["human:other"], content="private-other-body")
    response = http.get("/v1/resources/catalog", headers=headers(idp, tenant))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    rows = response.json()["items"]
    assert [r["resource_id"] for r in rows] == [mount["resource_id"]]
    assert "content" not in rows[0] and "subjects" not in rows[0]
    assert response.json()["complete"] is False
    assert idp.fetches > 0


def test_missing_or_foreign_version_and_wrong_digest_fail_closed(setup):
    http, idp, tenant = setup
    mount = create(setup)
    assert validate(setup, [mount | {"sha256": "0" * 64}]).status_code == 409
    assert validate(setup, [mount | {"version": "missing"}]).status_code == 409
    foreign = http.post("/v1/resources/validate", headers=headers(idp, tenant + "-foreign"), json={"mounts": [mount]})
    assert foreign.status_code == 409
    assert http.get("/v1/resources/catalog", headers=headers(idp, tenant + "-foreign")).json()["items"] == []


def test_revocation_is_observed_on_every_resolve_not_just_initial_validation(setup, client):
    http, idp, tenant = setup
    mount = create(setup)
    raw = idp.token({"tenant": tenant, "sub": "alice"})
    principal = dataclasses.replace(auth.principal_from_claims({"tenant": tenant, "sub": "alice"}), token=raw)
    config = {"resource_mounts": [mount]}
    first = client.portal.call(resources.resolve_mounts, config, principal)
    assert "exact referenced knowledge" in first.content
    assert first.resources[0]["sha256"] == mount["sha256"]
    assert validate(setup, [mount]).status_code == 200
    path = f"/admin/resource-versions/{mount['kind']}/{mount['resource_id']}/{mount['version']}/access"
    assert http.put(path, headers=headers(idp, tenant, "admin", True), json={"subjects": []}).status_code == 200
    assert validate(setup, [mount]).status_code == 409
    with pytest.raises(resources.ResourceMountError, match="revoked"):
        client.portal.call(resources.resolve_mounts, config, principal)
    assert http.get("/v1/resources/catalog", headers=headers(idp, tenant)).json()["items"] == []


@pytest.mark.parametrize(
    ("access", "claims"),
    [({"groups": ["/research"]}, {"groups": ["/research"]}), ({"roles": ["reader"]}, {"realm_access": {"roles": ["reader"]}})],
)
def test_signed_groups_and_roles_can_authorize_but_headers_cannot(setup, access, claims):
    http, idp, tenant = setup
    mount = create(setup, subjects=[], **access)
    assert validate(setup, [mount], **claims).status_code == 200
    response = http.post(
        "/v1/resources/validate",
        json={"mounts": [mount]},
        headers=headers(idp, tenant) | {"X-AI-Roles": "reader", "X-AI-Groups": "/research"},
    )
    assert response.status_code == 409


def test_admin_management_role_does_not_bypass_resource_consumption_acl(setup):
    http, idp, tenant = setup
    mount = create(setup)
    response = http.post("/v1/resources/validate", headers=headers(idp, tenant, "admin", True), json={"mounts": [mount]})
    assert response.status_code == 409
    service = bearer(idp.token(app_claims("console-api", tenant=tenant, realm_access={"roles": ["platform-admin"]})))
    assert http.post("/v1/resources/validate", headers=service, json={"mounts": [mount]}).status_code == 403


def test_integrity_detects_out_of_band_content_changes(setup, client):
    _, idp, tenant = setup
    mount = create(setup)

    async def tamper():
        async with SessionLocal() as session:
            row = await session.scalar(select(resources.ResourceVersion).where(resources.ResourceVersion.tenant_id == tenant))
            row.content = "tampered content"
            await session.commit()

    client.portal.call(tamper)
    response = validate(setup, [mount])
    assert response.status_code == 409 and "tampered" not in response.text


def test_dataset_actual_json_version_is_consumed_and_metadata_is_not_content(setup, client):
    _, idp, tenant = setup
    mount = create(setup, kind="dataset", content='[{"amount_minor":123,"currency":"CNY"}]')
    principal = dataclasses.replace(auth.principal_from_claims({"tenant": tenant, "sub": "alice"}), token=idp.token({"sub": "alice"}))
    resolved = client.portal.call(resources.resolve_mounts, {"resource_mounts": [mount]}, principal)
    actual = json.loads(resolved.content.splitlines()[-1])
    assert json.loads(actual["content"])[0]["amount_minor"] == 123
    assert "content" not in resolved.resources[0]
    assert resolved.resources[0]["media_type"] == "application/json"


@pytest.mark.parametrize("patch", [{"resource_mounts": None}, {"resource_mounts": [{}]}, {"resource_mounts": "id-only"}])
def test_invalid_reference_shapes_are_rejected(patch):
    with pytest.raises(resources.ResourceMountError):
        resources.parse_mounts(patch)


def test_duplicate_and_unbounded_references_rejected(setup):
    mount = create(setup)
    assert validate(setup, [mount, mount]).status_code == 409
    assert validate(setup, [mount] * 9).status_code == 422


def test_disabled_or_non_signed_profile_fails_closed_without_affecting_legacy_agents(setup, client, monkeypatch):
    _, _, _ = setup
    mount = create(setup)
    monkeypatch.delenv("RUNTIME_RESOURCE_MOUNTS")
    assert validate(setup, [mount]).status_code == 503
    assert client.portal.call(resources.resolve_mounts, {}, None).content == ""
    monkeypatch.setenv("RUNTIME_RESOURCE_MOUNTS", "1")
    monkeypatch.setattr(auth, "settings", dataclasses.replace(auth.settings, auth_required=False))
    assert validate(setup, [mount]).status_code == 503


def test_audit_records_digest_and_permission_counts_not_resource_content(setup, client):
    _, _, tenant = setup
    create(setup, content="sensitive-synthetic-value")

    async def audits():
        async with SessionLocal() as session:
            rows = (await session.scalars(select(Audit).where(Audit.tenant_id == tenant, Audit.action == "resource.create"))).all()
            return [r.detail for r in rows]

    values = client.portal.call(audits)
    assert len(values) == 1 and values[0]["sha256"]
    assert "sensitive-synthetic-value" not in json.dumps(values)


@pytest.mark.parametrize(("synthetic", "content"), [(1, "[]"), (True, "[NaN]"), (True, "[Infinity]")])
def test_local_dataset_requires_explicit_scope_and_standard_json(synthetic, content):
    with pytest.raises(ValueError):
        resources.Create(kind="dataset", resource_id="source", version="1", title="synthetic", content=content, synthetic=synthetic)
