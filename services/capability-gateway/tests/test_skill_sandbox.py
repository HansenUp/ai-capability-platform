"""F3 切片3：Skill 沙箱试跑（/skills/{n}/versions/{v}/sandbox-run）。

覆盖判据 F3-SKL-01（真实隔离执行）与 F3-SKL-02（仅 sandbox 记录 + S9 零改动）：
- 包内有 scripts/*.py：真实子进程执行，stdin→stdout 观测，耗时/退出码可读
- 无网络：子进程内 socket 被 shim 拒绝（脚本尝试联网即失败）
- 超时强杀：timed_out=true + 审计 error_code=sandbox_timeout
- 包内无 scripts：mode=instructional、executable=false（如实不可执行，不伪造输出）
- S9 零改动：状态与事件数在沙箱前后不变；无法导入 skill_repo 写路径
- 只对审核前版本开放（listed 等 409）；未知版本 404
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from gateway_testkit import Upstream
from skill_testkit import files, tgz

from capability_gateway import main, state

c = TestClient(main.app)


def upload(name: str, version: str = "1.0.0", *, scripts: dict[str, bytes] | None = None,
           sandbox: str = "none") -> dict:
    """上传一个 Skill 源包（走真实 POST /skills：扫描 + 状态 submitted→scanned）。"""
    pkg = files(name, sandbox=sandbox if scripts else sandbox)
    if scripts:
        pkg.update(scripts)
        pkg["SKILL.md"] = pkg["SKILL.md"].replace(b"ai-platform.sandbox: none", b"ai-platform.sandbox: read-only")
    r = c.post("/skills", files={"package": (f"{name}.tgz", tgz(pkg), "application/gzip")},
               headers={"X-Gateway-Client": "ai-runtime-svc", "X-AI-Subject": "alice",
                        "X-AI-Tenant": "default", "X-Gateway-Admin-Token": "dev"})
    assert r.status_code == 201, r.text
    return r.json()


async def _version(name: str, version: str = "1.0.0"):
    rec = await state.skills.get(name, version)
    assert rec is not None
    return rec


async def _events(name: str, version: str) -> int:
    return len(await state.skills.events(name, version))


def test_sandbox_runs_packaged_script_and_audits(up: Upstream) -> None:
    """真实执行：入口脚本读 stdin 写 stdout；审计含耗时、退出码、摘要；S9 状态与事件数不变。"""
    script = b"""import json, sys
data = sys.stdin.read().strip()
print(json.dumps({"echo": data, "ok": True}, ensure_ascii=False))
"""
    upload("sandbox-code", scripts={"scripts/main.py": script})
    import asyncio

    before_status = asyncio.run(_version("sandbox-code")).status
    before_events = asyncio.run(_events("sandbox-code", "1.0.0"))
    r = c.post("/skills/sandbox-code/versions/1.0.0/sandbox-run",
               json={"sample_input": "总结工单 T-1001"},
               headers={"X-Gateway-Admin-Token": "dev", "X-Operator": "alice"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "code" and body["executable"] is True
    assert body["exit_code"] == 0 and body["timed_out"] is False and body["duration_ms"] >= 0
    assert '{"echo": "总结工单 T-1001", "ok": true}' in body["output"]["stdout"]
    assert body["s9_state_touched"] is False and body["network_isolated"] is True
    # S9 零改动
    assert asyncio.run(_version("sandbox-code")).status == before_status
    assert asyncio.run(_events("sandbox-code", "1.0.0")) == before_events
    # 审计可读
    audits = c.get("/skills/sandbox-code/versions/1.0.0/sandbox-runs", headers={"X-Gateway-Admin-Token": "dev"}).json()
    assert len(audits) == 1 and audits[0]["id"] == body["audit_id"]
    assert audits[0]["mode"] == "code" and audits[0]["entrypoint"] == "scripts/main.py"
    assert audits[0]["output_digest"] and audits[0]["exit_code"] == 0 and audits[0]["operator"] == "alice"


def test_sandbox_blocks_network(up: Upstream) -> None:
    """禁网 shim：脚本尝试建立 socket 即失败，暴露为退出码非零 + 错误输出（不静默通过）。"""
    script = b"""import socket
socket.create_connection(("127.0.0.1", 80), timeout=1)
print("should-not-reach")
"""
    upload("sandbox-net", scripts={"scripts/net.py": script})
    r = c.post("/skills/sandbox-net/versions/1.0.0/sandbox-run",
               json={"sample_input": "x"}, headers={"X-Gateway-Admin-Token": "dev"})
    assert r.status_code == 200
    body = r.json()
    assert body["exit_code"] not in (0, None) and "should-not-reach" not in body["output"]["stdout"]
    assert "network access is disabled" in body["output"]["stderr"]


def test_sandbox_timeout_is_reported(up: Upstream, monkeypatch: pytest.MonkeyPatch) -> None:
    """超时强杀：timed_out=true、审计 error_code=sandbox_timeout（不放宽为成功）。"""
    monkeypatch.setattr("capability_gateway.skill_sandbox.SANDBOX_TIMEOUT_S", 1)
    script = b"""import time
time.sleep(30)
print("never")
"""
    upload("sandbox-slow", scripts={"scripts/slow.py": script})
    r = c.post("/skills/sandbox-slow/versions/1.0.0/sandbox-run",
               json={"sample_input": "x"}, headers={"X-Gateway-Admin-Token": "dev"})
    assert r.status_code == 200
    body = r.json()
    assert body["timed_out"] is True and body["exit_code"] is None
    audits = c.get("/skills/sandbox-slow/versions/1.0.0/sandbox-runs", headers={"X-Gateway-Admin-Token": "dev"}).json()
    assert audits[0]["error_code"] == "sandbox_timeout" and audits[0]["timed_out"] is True


def test_instructional_skill_is_honest_not_executed(up: Upstream) -> None:
    """无 scripts 的纯指令型 Skill：executable=false + 原因；不伪造输出；仍留审计。"""
    upload("sandbox-doc")
    r = c.post("/skills/sandbox-doc/versions/1.0.0/sandbox-run",
               json={"sample_input": "x"}, headers={"X-Gateway-Admin-Token": "dev"})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "instructional" and body["executable"] is False
    assert "no scripts" in body["output"]["reason"]
    assert body["output"].get("stdout") is None  # 没有伪造执行输出
    assert body["skill_md_excerpt"] and body["sample_cases"]


def test_sandbox_only_for_pre_review_versions(up: Upstream) -> None:
    upload("sandbox-state")
    assert c.post("/skills/nope/versions/1.0.0/sandbox-run", json={},
                  headers={"X-Gateway-Admin-Token": "dev"}).status_code == 404
    # 手动推进到 listed（模拟已上架）→ 沙箱拒绝
    import asyncio

    from capability_gateway.skill_repo import SkillEvent, now

    async def promote() -> None:
        rec = await state.skills.get("sandbox-state", "1.0.0")
        assert rec is not None
        listed = rec.model_copy(update={"status": "listed", "reviewed_by": "bob", "listed_at": now()})
        await state.skills.save(listed, [SkillEvent(name=rec.name, version=rec.version, event="listed", actor="bob",
                                                    detail={}, at=now())])

    asyncio.run(promote())
    r = c.post("/skills/sandbox-state/versions/1.0.0/sandbox-run", json={},
               headers={"X-Gateway-Admin-Token": "dev"})
    assert r.status_code == 409 and r.json()["code"] == "sandbox_unavailable"
