"""Release endpoints cannot turn a formal quality reference into a trusted flag."""

from __future__ import annotations

import uuid

from test_r2_quality_gate import payload

from console_api import eval_gate
from console_api.db import AgentVersion
from console_api.main import _config_digest

ADMIN = {"X-Console-User": "quality-admin", "X-Console-Role": "TENANT_ADMIN"}


def test_formal_publish_and_canary_verify_runtime_summary(c, runtime, monkeypatch):
    agent = "release-" + uuid.uuid4().hex[:10]
    body = {"agent_id": agent, "version": "1", "harness": "mock", "config": {"tools": [], "skills": []}}
    saved = c.post("/agents", headers=ADMIN, json=body)
    assert saved.status_code == 201, saved.text
    row = saved.json()
    monkeypatch.setattr(eval_gate, "MODE", "formal")
    path = f"/agents/{agent}/versions/1"
    before = len(runtime.calls)
    assert c.post(path + "/publish", headers=ADMIN, json={"eval_passed": True}).status_code == 409
    assert len(runtime.calls) == before
    ref = "quality:" + str(uuid.uuid4())
    summary = payload(ref)
    summary["binding"].update(
        agent_id=agent,
        tenant_id="default",
        config_digest=_config_digest(
            AgentVersion(system_prompt=row["system_prompt"], model_alias=row["model_alias"], harness=row["harness"], config=row["config"])
        ),
    )
    runtime.responses[("GET", "/admin/quality/reports/" + ref[8:])] = summary
    rejected = c.post(path + "/publish", headers=ADMIN, json={"eval_run_ref": ref, "eval_passed": True})
    assert rejected.status_code == 200, rejected.text
    summary["publish_eligible"] = False
    assert c.put(path + "/canary", headers=ADMIN, json={"percent": 100, "eval_run_ref": ref, "eval_passed": True}).status_code == 409
    monkeypatch.setattr(eval_gate, "MODE", "flag")
    assert c.put(path + "/canary", headers=ADMIN, json={"percent": 100, "eval_run_ref": ref, "eval_passed": True}).status_code == 409


def test_langfuse_mode_does_not_accept_bounded_quality_as_replacement(c, runtime, monkeypatch):
    agent = "legacy-" + uuid.uuid4().hex[:10]
    assert c.post("/agents", headers=ADMIN, json={"agent_id": agent, "version": "1"}).status_code == 201
    monkeypatch.setattr(eval_gate, "MODE", "langfuse")
    response = c.post(
        f"/agents/{agent}/versions/1/publish", headers=ADMIN, json={"eval_run_ref": "quality:" + str(uuid.uuid4()), "eval_passed": True}
    )
    assert response.status_code == 409, response.text
