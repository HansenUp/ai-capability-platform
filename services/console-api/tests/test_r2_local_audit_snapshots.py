"""Real Console persistence of bounded release/assignment audit transitions."""

from __future__ import annotations

import json
from uuid import uuid4

from console_api.audit_snapshots import rollback_snapshot


def scope():
    return {"X-Console-User": "owner", "X-Console-Role": "TENANT_ADMIN", "X-Console-Tenant": "local-c-" + uuid4().hex}


def create(c, headers, agent="audit@agent", version="1"):
    response = c.post(
        "/agents",
        headers=headers,
        json={
            "agent_id": agent,
            "version": version,
            "system_prompt": "SECRET_PROMPT",
            "harness": "mock",
            "config": {"private": "SECRET_CONFIG", "credential": "SECRET_JWT"},
        },
    )
    assert response.status_code == 201, response.text


def publish(c, headers, version="1", percent=20):
    response = c.post(
        f"/agents/audit@agent/versions/{version}/publish", headers=headers, json={"eval_passed": True, "canary_percent": percent}
    )
    assert response.status_code == 200, response.text


def audits(c, headers, action):
    return c.get("/audit/search", headers=headers, params={"action": action}).json()["items"]


def test_canary_records_frozen_before_after_without_private_bodies(c):
    headers = scope()
    create(c, headers)
    publish(c, headers)
    assert (
        c.put(
            "/agents/audit@agent/versions/1/canary", headers=headers, json={"percent": 65, "allowlist": ["human:PRIVATE_ACL"]}
        ).status_code
        == 200
    )
    row = audits(c, headers, "agent.canary")[0]
    detail = row["detail"]
    assert detail["from"] == 20 and detail["to"] == 65
    assert detail["before"]["canary_percent"] == 20 and detail["after"]["canary_percent"] == 65
    assert detail["before"]["allowlist_count"] == 0 and detail["after"]["allowlist_count"] == 1
    assert detail["before"]["allowlist_digest"] != detail["after"]["allowlist_digest"]
    assert detail["before"]["config_digest"] == detail["after"]["config_digest"]
    assert detail["_resource"]["agent_id"] == "audit@agent"
    assert not any(secret in json.dumps(detail) for secret in ["SECRET_PROMPT", "SECRET_CONFIG", "SECRET_JWT", "PRIVATE_ACL"])


def test_rollback_records_target_and_every_retired_version(c):
    headers = scope()
    for version in ["1", "2"]:
        create(c, headers, version=version)
        publish(c, headers, version=version)
    assert c.post("/agents/audit@agent/versions/1/rollback", headers=headers).status_code == 200
    detail = audits(c, headers, "agent.rollback")[0]["detail"]
    assert detail["retired"] == ["2"]
    assert detail["before"]["target"]["canary_percent"] == 20
    assert detail["after"]["target"]["canary_percent"] == 100
    before = {row["version"]: row["status"] for row in detail["before"]["affected_versions"]}
    after = {row["version"]: row["status"] for row in detail["after"]["affected_versions"]}
    assert before == {"1": "published", "2": "published"}
    assert after == {"1": "published", "2": "retired"}
    assert detail["before"]["affected_digest"] != detail["after"]["affected_digest"]
    assert not detail["after"]["truncated"]
    # A previously retired target is included in the frozen transition as well.
    assert c.post("/agents/audit@agent/versions/2/rollback", headers=headers).status_code == 200
    next_detail = audits(c, headers, "agent.rollback")[0]["detail"]
    assert next_detail["before"]["target"]["status"] == "retired"
    assert next_detail["after"]["target"]["status"] == "published"
    assert {row["version"]: row["status"] for row in next_detail["after"]["affected_versions"]} == {"1": "retired", "2": "published"}


def test_remote_failure_has_no_committed_audit_or_fabricated_state(c, runtime):
    headers = scope()
    create(c, headers)
    publish(c, headers)
    try:
        runtime.fail_with = 409
        assert c.put("/agents/audit@agent/versions/1/canary", headers=headers, json={"percent": 75}).status_code == 502
        assert c.post("/agents/audit@agent/versions/1/rollback", headers=headers).status_code == 502
    finally:
        runtime.fail_with = None
    assert audits(c, headers, "agent.canary") == [] and audits(c, headers, "agent.rollback") == []
    assert c.get("/agents", headers=headers).json()[0]["canary"]["percent"] == 20


def test_assignment_keeps_legacy_users_and_tracks_exact_transition(c):
    headers = scope()
    create(c, headers)
    alice = headers | {"X-Console-User": "alice", "X-Console-Role": "ADMIN"}
    body = {"users": ["alice", "owner", "alice"]}
    assert c.put("/agents/audit@agent/admins", headers=headers, json=body).status_code == 200
    detail = audits(c, headers, "agent.assignment")[0]["detail"]
    assert detail["users"] == ["alice", "owner"]
    assert detail["before"] == {"users": ["owner"]}
    assert detail["after"] == {"users": ["alice", "owner"]}
    identifier = audits(c, headers, "agent.assignment")[0]["id"]
    assert c.get(f"/audit/{identifier}", headers=alice).status_code == 200
    assert c.put("/agents/audit@agent/admins", headers=headers, json={"users": ["owner"]}).status_code == 200
    assert c.get(f"/audit/{identifier}", headers=alice).status_code == 404


def test_other_tenant_or_unassigned_agent_never_gets_transition(c):
    headers = scope()
    create(c, headers)
    create(c, headers, agent="audit@agent@private")
    publish(c, headers)
    assert c.put("/agents/audit@agent/versions/1/canary", headers=headers, json={"percent": 40}).status_code == 200
    row = audits(c, headers, "agent.canary")[0]
    foreign = headers | {"X-Console-Tenant": "foreign-" + uuid4().hex}
    assert c.get(f"/audit/{row['id']}", headers=foreign).status_code == 404
    assert c.put("/agents/audit@agent/admins", headers=headers, json={"users": ["owner", "alice"]}).status_code == 200
    alice = headers | {"X-Console-User": "alice", "X-Console-Role": "ADMIN"}
    assert c.put("/agents/audit@agent@private/admins", headers=headers, json={"users": ["owner"]}).status_code == 200
    # A display-prefix relationship cannot disclose another Agent's new transitions.
    assert all(row["detail"]["_resource"]["agent_id"] == "audit@agent" for row in c.get("/audit", headers=alice).json())
    assert c.put("/agents/audit@agent@private/versions/1/canary", headers=alice, json={"percent": 40}).status_code == 403
    assert c.get("/audit", headers=foreign).json() == []


def test_rejected_draft_canary_does_not_add_audit(c):
    headers = scope()
    create(c, headers)
    assert c.put("/agents/audit@agent/versions/1/canary", headers=headers, json={"percent": 30}).status_code == 409
    assert audits(c, headers, "agent.canary") == []


def test_large_rollback_projection_is_bounded_without_dropping_digest_scope():
    rows = [{"version": str(i), "status": "published"} for i in range(101)]
    result = rollback_snapshot(rows[0], rows)
    assert len(result["affected_versions"]) == 100 and result["affected_total"] == 101 and result["truncated"]
    changed = [dict(row) for row in rows]
    visible = {row["version"] for row in result["affected_versions"]}
    omitted = next(row for row in changed if row["version"] not in visible)
    omitted["status"] = "retired"
    assert rollback_snapshot(rows[0], changed)["affected_digest"] != result["affected_digest"]
