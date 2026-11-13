"""Read-baseline CAS at the actual Console HTTP/ORM boundary."""
import uuid

import pytest


def setup_draft(c):
    headers = {"X-Console-User": "draft-owner", "X-Console-Role": "ADMIN", "X-Console-Tenant": "edit-" + uuid.uuid4().hex}
    body = {
        "agent_id": "draft", "version": "1", "system_prompt": "initial",
        "config": {"extension": {"keep": True}}, "expected_revision": 0,
    }
    response = c.post("/agents", headers=headers, json=body)
    assert response.status_code == 201, response.text
    assert response.json()["revision"] == 1
    return headers, body


def test_two_readers_cannot_silently_overwrite_first_saved_edit(c):
    headers, body = setup_draft(c)
    first = c.get("/agents", headers=headers).json()[0]
    second = c.get("/agents", headers=headers).json()[0]
    saved = c.post("/agents", headers=headers, json=body | {"expected_revision": first["revision"], "system_prompt": "first editor"})
    assert saved.status_code == 201 and saved.json()["revision"] == 2
    rejected = c.post("/agents", headers=headers, json=body | {"expected_revision": second["revision"], "system_prompt": "stale editor"})
    assert rejected.status_code == 409
    current = c.get("/agents", headers=headers).json()[0]
    assert current["system_prompt"] == "first editor" and current["revision"] == 2
    assert current["config"] == body["config"]
    retry = c.post("/agents", headers=headers, json=body | {"expected_revision": current["revision"], "system_prompt": "reviewed merge"})
    assert retry.status_code == 201 and retry.json()["revision"] == 3


def test_create_only_and_missing_target_do_not_overwrite_or_create(c):
    headers, body = setup_draft(c)
    assert c.post("/agents", headers=headers, json=body | {"system_prompt": "duplicate"}).status_code == 409
    assert c.post("/agents", headers=headers, json=body | {"version": "missing", "expected_revision": 1}).status_code == 409
    assert [row["version"] for row in c.get("/agents", headers=headers).json()] == ["1"]


@pytest.mark.parametrize("revision", [None, True, False, -1, 1.5, "1"])
def test_invalid_revision_is_rejected_without_mutation(c, revision):
    headers, body = setup_draft(c)
    assert c.post("/agents", headers=headers, json=body | {"expected_revision": revision, "system_prompt": "bad"}).status_code == 422
    assert c.get("/agents", headers=headers).json()[0]["system_prompt"] == "initial"


def test_stale_revision_does_not_bypass_assignment(c):
    headers, body = setup_draft(c)
    rejected = c.post("/agents", headers=headers | {"X-Console-User": "other"}, json=body | {"expected_revision": 1})
    assert rejected.status_code == 403


def test_legacy_omission_retains_existing_api_contract(c):
    headers, body = setup_draft(c)
    body.pop("expected_revision")
    response = c.post("/agents", headers=headers, json=body | {"system_prompt": "legacy"})
    assert response.status_code == 201 and response.json()["revision"] == 2
