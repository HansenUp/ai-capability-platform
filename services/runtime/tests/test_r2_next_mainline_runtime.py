"""Original-source input integrity remains authoritative after quality freezing."""
from __future__ import annotations

import time

from test_r2_governed_replay_quality import configure, governed, source, start  # noqa: F401
from test_r2_isolated_quality_chain import freeze
from test_r2_quality_integration import quality_chain  # noqa: F401

from runtime.state import db


def test_frozen_interactive_source_fingerprint_corruption_blocks_report_and_release(governed):  # noqa: F811
    configure(governed, "interactive")
    client, _, owner, admin, _, agent, _ = governed
    run_id = source(governed, '!tool request_user_input {"prompt":"请选择合成颜色","schema":{"type":"string"}}')
    events = client.get(f"/v1/runs/{run_id}/events", headers=owner).json()
    call_id = next(event["payload"]["call_id"] for event in events if event["type"] == "input.requested")
    answered = client.post(f"/v1/runs/{run_id}/input", headers=owner,
                          json={"kind": "answer", "call_id": call_id, "value": "蓝色"})
    assert answered.status_code == 200, answered.text
    # /input automatically queues durable Runs. Observe its real completion;
    # a second /resume races with that worker and can validly see a terminal Run.
    deadline = time.monotonic() + 10
    while True:
        current = client.get(f"/v1/runs/{run_id}", headers=owner)
        assert current.status_code == 200, current.text
        state = current.json()["state"]
        if state != "working" or time.monotonic() >= deadline:
            break
    assert state == "completed", current.text
    completed_events = client.get(f"/v1/runs/{run_id}/events", headers=owner)
    assert completed_events.status_code == 200, completed_events.text
    records = completed_events.json()
    assert sum(event["type"] == "input.provided" for event in records) == 1
    assert sum(event["type"] == "tool.result" for event in records) == 1
    assert any(event["type"] == "run.state_changed" and event["payload"].get("to") == "completed" for event in records)
    _, dataset = freeze(client, owner, run_id, agent)
    result = start(governed, dataset)
    report_url = f'/v1/quality/regressions/{result["regression_id"]}/report'
    good = client.get(report_url, headers=owner)
    assert good.status_code == 200 and good.json()["publish_eligible"] is True, good.text

    async def fingerprint(value=None):
        async with db.SessionLocal() as session:
            row = await session.get(db.RunInput, run_id)
            previous = row.fingerprint
            row.fingerprint = value if value is not None else "0" * 64
            await session.commit()
            return previous

    original = client.portal.call(fingerprint)
    try:
        blocked = client.get(report_url, headers=owner)
        assert blocked.status_code == 200, blocked.text
        assert blocked.json()["publish_eligible"] is False, blocked.text
        assert blocked.json()["verified_count"] == 0, blocked.text
        release = client.post(f"/admin/agents/{agent}/versions/1/publish", headers=admin,
                              json={"rollout_percent": 100, "eval_run_ref": good.json()["report_id"]})
        assert release.status_code == 409, release.text
    finally:
        client.portal.call(fingerprint, original)
    restored = client.get(report_url, headers=owner)
    assert restored.status_code == 200 and restored.json()["publish_eligible"] is True, restored.text
