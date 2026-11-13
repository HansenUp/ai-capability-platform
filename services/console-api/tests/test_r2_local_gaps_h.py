"""H independent current-batch structured-audit adversarial checks."""

from uuid import uuid4


def test_new_transition_search_cursor_rechecks_current_assignment_without_private_bodies(c):
    tenant = "h-local-" + uuid4().hex
    agent = "h-local@private"
    owner = {"X-Console-User": "owner", "X-Console-Role": "TENANT_ADMIN", "X-Console-Tenant": tenant}
    alice = owner | {"X-Console-User": "alice", "X-Console-Role": "ADMIN"}
    for version in ["1", "2"]:
        assert (
            c.post(
                "/agents",
                headers=owner,
                json={
                    "agent_id": agent,
                    "version": version,
                    "system_prompt": "H_PRIVATE_PROMPT",
                    "harness": "mock",
                    "config": {"nested": {"body": "H_PRIVATE_CONFIG", "token": "H_PRIVATE_TOKEN"}},
                },
            ).status_code
            == 201
        )
        assert (
            c.post(
                f"/agents/{agent}/versions/{version}/publish", headers=owner, json={"eval_passed": True, "canary_percent": 20}
            ).status_code
            == 200
        )
        assert (
            c.put(
                f"/agents/{agent}/versions/{version}/canary", headers=owner, json={"percent": 30, "allowlist": ["human:H_PRIVATE_ACL"]}
            ).status_code
            == 200
        )
    assert c.put(f"/agents/{agent}/admins", headers=owner, json={"users": ["owner", "alice"]}).status_code == 200
    query = {"action": "agent.canary", "limit": 1}
    first = c.get("/audit/search", headers=alice, params=query)
    assert first.status_code == 200
    assert len(first.json()["items"]) == 1 and first.json()["next_before_id"] is not None
    item = first.json()["items"][0]
    detail = c.get(f"/audit/{item['id']}", headers=alice)
    for response in [first, detail]:
        for private in ["H_PRIVATE_PROMPT", "H_PRIVATE_CONFIG", "H_PRIVATE_TOKEN", "H_PRIVATE_ACL"]:
            assert private not in response.text
    assert item["detail"]["before"]["canary_percent"] == 20
    assert item["detail"]["after"]["canary_percent"] == 30
    assert c.put(f"/agents/{agent}/admins", headers=owner, json={"users": ["owner"]}).status_code == 200
    revoked = c.get("/audit/search", headers=alice, params=query | {"before_id": first.json()["next_before_id"]})
    assert revoked.status_code == 200 and revoked.json()["items"] == []
    assert revoked.json()["next_before_id"] is None
    assert c.get(f"/audit/{item['id']}", headers=alice).status_code == 404
