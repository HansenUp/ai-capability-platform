"""Release stale-page protection, before evaluation or remote mutations."""
import uuid

import pytest


@pytest.fixture
def release(c):
    nonce = uuid.uuid4().hex
    headers = {"X-Console-User": "release-owner", "X-Console-Role": "ADMIN", "X-Console-Tenant": "release-" + nonce}
    draft = {"agent_id": "release-" + nonce, "version": "1", "system_prompt": "first", "model_alias": "mock", "harness": "mock", "config": {"tools": []}}
    assert c.post("/agents", headers=headers, json=draft).status_code == 201
    return c, headers, draft, f"/agents/{draft['agent_id']}/versions/1"


@pytest.mark.parametrize("operation", ["publish", "canary"])
def test_stale_release_rejected_before_any_runtime_call(release, runtime, operation):
    c, headers, draft, path = release
    if operation == "canary":
        assert c.post(path + "/publish", headers=headers, json={"eval_passed": True}).status_code == 200
    else:
        assert c.post("/agents", headers=headers, json=draft | {"system_prompt": "changed"}).status_code == 201
    before = len(runtime.calls)
    send = c.post if operation == "publish" else c.put
    payload = {"eval_passed": True} if operation == "publish" else {"percent": 50}
    result = send(path + "/" + operation, headers=headers, json=payload | {"expected_revision": 1})
    assert result.status_code == 409, result.text
    assert "revision" in result.json()["detail"]
    assert runtime.calls[before:] == []
    # Correct current revision can continue through the actual release endpoint.
    accepted = send(path + "/" + operation, headers=headers, json=payload | {"expected_revision": 2})
    assert accepted.status_code == 200, accepted.text
    assert len(runtime.calls) > before


@pytest.mark.parametrize("operation", ["publish", "canary"])
@pytest.mark.parametrize("revision", [None, True, False, 0, -1, "1", 1.0])
def test_revision_is_strict_positive_and_explicit_null_rejected(release, runtime, operation, revision):
    c, headers, _, path = release
    before = len(runtime.calls)
    send = c.post if operation == "publish" else c.put
    body = {"eval_passed": True} if operation == "publish" else {"percent": 50}
    result = send(path + "/" + operation, headers=headers, json=body | {"expected_revision": revision})
    assert result.status_code == 422, result.text
    assert runtime.calls[before:] == []


def test_omitted_revision_remains_compatible(release):
    c, headers, _, path = release
    assert c.post(path + "/publish", headers=headers, json={"eval_passed": True}).status_code == 200
    result = c.put(path + "/canary", headers=headers, json={"percent": 50})
    assert result.status_code == 200, result.text
