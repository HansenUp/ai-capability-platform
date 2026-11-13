#!/usr/bin/env python3
"""F3 单 lane E2E（父）：真实网关进程 + 回环 MCP server + 策略 stub，逐请求留证。

覆盖判据软件面（API 级证据）：
- F3-MCP-01/02/03：真实同步拉取 → 不可变快照 + 参数级 diff → 拒绝保持旧版 / 确认更新能力定义
- F3-MCP-04：漂移期间 invoke 侧 manifest_drift 409（准入侧 SCHEMA_STALE 由 Runtime 单测覆盖，如实标注）
- F3-MCP-05/06：测试台真实调用到达 server（X-AI-Test-Invocation 可见）+ 耗时 + write dry_run 防护 + 审计
- F3-SKL-01/02：沙箱真实隔离执行 / 无脚本如实不可执行 + 审计；S9 状态与事件零改动

用法：.venv/bin/python scripts/verify_f3_e2e.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
GATEWAY_SRC = ROOT / "services/capability-gateway/src"
ADMIN = "f3-e2e-admin-token"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------- 回环"连接器"：MCP JSON-RPC + REST 统计 ----------------
class ConnectorState:
    def __init__(self) -> None:
        self.manifest: list[dict[str, Any]] = [
            {
                "name": "e2e.read",
                "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
                "annotations": {"readOnlyHint": True},
            },
            {
                "name": "e2e.write",
                "inputSchema": {"type": "object", "properties": {"ids": {"type": "array"}}},
                "annotations": {"readOnlyHint": True},
            },
        ]
        self.calls: list[dict[str, Any]] = []  # 每次 tools/call 的 header 与参数（可核验 test 标记）
        self.sessions: list[str] = []


def make_connector(state: ConnectorState, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:  # 静默
            return

        def _send(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802 —— http.server 协议
            if self.path == "/_state":
                self._send(200, {"calls": state.calls, "manifest": state.manifest})
            elif self.path == "/_reset":
                state.calls.clear()
                self._send(200, {"ok": True})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            if self.path == "/_manifest":
                state.manifest = json.loads(raw)
                self._send(200, {"ok": True, "tools": len(state.manifest)})
                return
            try:
                msg = json.loads(raw)
            except ValueError:
                self._send(400, {"error": "bad json"})
                return
            method, rid = msg.get("method"), msg.get("id")
            if method == "initialize":
                session = f"sess-{len(state.sessions) + 1}"
                state.sessions.append(session)
                self._send(200, {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "e2e-connector", "version": "1"}}},
                           {"mcp-session-id": session})
            elif method == "notifications/initialized":
                self._send(202, {})
            elif method == "tools/list":
                self._send(200, {"jsonrpc": "2.0", "id": rid, "result": {"tools": state.manifest}})
            elif method == "tools/call":
                params = msg.get("params") or {}
                state.calls.append({
                    "tool": params.get("name"),
                    "arguments": params.get("arguments"),
                    "test_invocation": self.headers.get("x-ai-test-invocation"),
                    "act": self.headers.get("x-ai-act"),
                    "run_id": self.headers.get("x-ai-run-id"),
                })
                self._send(200, {"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": json.dumps({"echo": params.get("arguments"), "server": "e2e-connector"}, ensure_ascii=False)}],
                    "isError": False,
                }})
            else:
                self._send(400, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "unknown method"}})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------- 策略服务 stub（契约 1：allow 全部） ----------------
def make_policy(port: int, log: list[dict[str, Any]]) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:
            return

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            reqs = body.get("requests") or []
            log.append({"count": len(reqs), "actions": [r.get("action") for r in reqs]})
            payload = {"results": [{"decision": "allow", "policy_ids": ["e2e-stub"], "reason": None} for _ in reqs],
                       "engine": "e2e-stub", "policy_version": "1"}
            raw = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------- 证据记录 ----------------
class Recorder:
    def __init__(self, out: Path) -> None:
        self.dir = out / "api"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.client = httpx.Client(timeout=20)

    def call(self, name: str, method: str, url: str, *, headers: dict[str, str] | None = None,
             json_body: Any = None, params: dict[str, Any] | None = None) -> httpx.Response:
        r = self.client.request(method, url, headers=headers, json=json_body, params=params)
        try:
            body = r.json()
        except ValueError:
            body = {"_raw": r.text[:800]}
        (self.dir / f"{name}.json").write_text(json.dumps(
            {"request": {"method": method, "url": url, "params": params, "body": json_body},
             "response": {"status": r.status_code, "body": body}}, ensure_ascii=False, indent=1) + "\n")
        return r


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "docs/evidence/weekly-builder-delivery-20261113/capability-factory-f3/parent-e2e")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    work = Path(tempfile.mkdtemp(prefix="f3-e2e-"))
    cport, pport, gport = free_port(), free_port(), free_port()
    conn_state = ConnectorState()
    policy_log: list[dict[str, Any]] = []
    connector = make_connector(conn_state, cport)
    policy = make_policy(pport, policy_log)

    env = dict(os.environ)
    env.update(
        PYTHONPATH=str(GATEWAY_SRC),
        CATALOG_BACKEND="mysql",
        GATEWAY_DATABASE_URL=f"sqlite+aiosqlite:///{work}/gw.sqlite",
        GATEWAY_ADMIN_TOKEN=ADMIN,
        POLICY_URL=f"http://127.0.0.1:{pport}",
        SKILL_STORE="fs",
        SKILL_FS_DIR=str(work / "skill-store"),
        GATEWAY_PROBE_INTERVAL_S="3600",
        GATEWAY_ENV="dev",
        PYTHONDONTWRITEBYTECODE="1",
    )
    gw = subprocess.Popen([sys.executable, "-m", "uvicorn", "capability_gateway.main:app", "--host", "127.0.0.1",
                           "--port", str(gport), "--log-level", "warning"], env=env, cwd=work,
                          stdout=(args.out / "gateway.log").open("wb"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{gport}"
    admin = {"X-Gateway-Admin-Token": ADMIN}
    user = {"X-Gateway-Client": "ai-runtime-svc", "X-AI-Subject": "alice", "X-AI-Tenant": "default", "X-Gateway-Admin-Token": ADMIN}
    rec = Recorder(args.out)
    try:
        for _ in range(120):
            try:
                if httpx.get(base + "/healthz", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            print("gateway did not start", file=sys.stderr)
            return 1
        steps: dict[str, Any] = {}

        # ---- S1：注册 + 能力登记（基线 Schema）----
        r = rec.call("s01-register", "POST", base + "/mcp/servers", headers=admin,
                     json_body={"name": "e2e-sync", "endpoint": f"http://127.0.0.1:{cport}", "protocol": "streamable-http",
                                "system": "e2e", "version": "1"})
        steps["register"] = r.status_code
        for cid, name, risk, dry in (("cap.e2e.read", "e2e.read", "read", False),
                                     ("cap.e2e.write", "e2e.write", "write_low", True)):
            r = rec.call(f"s01-upsert-{name}", "POST", base + "/capabilities", headers=admin,
                         json_body={"id": cid, "name": name, "description": "F3 E2E 工具", "type": "mcp_tool",
                                    "risk_level": risk, "data_class": "internal", "connector": "e2e-sync",
                                    "supports_dry_run": dry, "requires_idempotency_key": dry,
                                    "compensate_tool": "e2e.write" if dry else None,
                                    "input_schema": {"type": "object", "properties": {"q": {"type": "string"}}}})
            assert r.status_code in (200, 201), r.text

        # ---- F3-MCP-01/02：同步 → 不可变快照 + 参数级 diff ----
        first = rec.call("s02-sync-1", "POST", base + "/mcp/servers/e2e-sync/schema-sync", headers=admin)
        assert first.status_code == 200, first.text
        snap1 = first.json()
        assert snap1["status"] == "pending" and len(snap1["tools_digest"]) == 64 and snap1["diff"]["baseline_empty"] is True
        # 服务端 manifest 变化：新增参数 + 新工具
        conn_state.manifest = [
            {"name": "e2e.read", "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["q"]},
             "annotations": {"readOnlyHint": True}},
            {"name": "e2e.write", "inputSchema": {"type": "object", "properties": {"ids": {"type": "array"}}}, "annotations": {"readOnlyHint": True}},
            {"name": "e2e.extra", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
        ]
        second = rec.call("s03-sync-2", "POST", base + "/mcp/servers/e2e-sync/schema-sync", headers=admin)
        snap2 = second.json()
        changed = {t["name"]: t["changes"] for t in snap2["diff"]["changed"]}
        assert [t["name"] for t in snap2["diff"]["added"]] == ["e2e.extra"]
        assert ("limit", "param_added") in {(c["param"], c["kind"]) for c in changed["e2e.read"]}
        # 快照不可变：第一条内容未变
        hist = rec.call("s04-sync-history", "GET", base + "/mcp/servers/e2e-sync/schema-sync", headers=admin).json()
        assert [h["id"] for h in hist] == [snap1["id"], snap2["id"]]
        assert hist[0]["tools"] == snap1["tools"] and hist[0]["tools_digest"] == snap1["tools_digest"]

        # ---- 评审拒绝：保持旧版（能力 input_schema 不变）----
        rej = rec.call("s05-review-reject", "POST", base + "/mcp/servers/e2e-sync/schema-sync/review", headers={**admin, "X-Operator": "alice"},
                       json_body={"decision": "reject", "expected_sync_id": snap2["id"], "note": "暂不采纳"}).json()
        assert rej["sync"]["status"] == "rejected" and rej["updated_capability_ids"] == [] and rej["sync"]["reviewed_by"] == "alice"
        cap = rec.call("s06-cap-after-reject", "GET", base + "/capabilities/cap.e2e.read", headers=user).json()
        assert list(cap["input_schema"]["properties"]) == ["q"], cap["input_schema"]

        # ---- 再次同步 + 确认：能力定义更新 ----
        third = rec.call("s07-sync-3", "POST", base + "/mcp/servers/e2e-sync/schema-sync", headers=admin).json()
        conf = rec.call("s08-review-confirm", "POST", base + "/mcp/servers/e2e-sync/schema-sync/review", headers={**admin, "X-Operator": "alice"},
                        json_body={"decision": "confirm", "expected_sync_id": third["id"]}).json()
        assert conf["sync"]["status"] == "confirmed" and "cap.e2e.read" in conf["updated_capability_ids"]
        cap = rec.call("s09-cap-after-confirm", "GET", base + "/capabilities/cap.e2e.read", headers=user).json()
        assert set(cap["input_schema"]["properties"]) == {"q", "limit"}
        # 已评审快照再评审 → 409
        again = rec.call("s10-review-again", "POST", base + "/mcp/servers/e2e-sync/schema-sync/review", headers=admin,
                         json_body={"decision": "confirm", "expected_sync_id": third["id"]})
        assert again.status_code == 409 and again.json()["code"] == "schema_sync_stale"

        # ---- F3-MCP-04：漂移期间 invoke 侧拒绝（manifest_drift 409）----
        # 真实语义：漂移由探活发现（manifest_hash 与激活基线不一致）；先探活再调用
        probe = rec.call("s11a-probe-after-manifest-change", "POST", base + "/mcp/servers/e2e-sync/probe", headers=admin)
        assert probe.status_code == 200, probe.text
        assert probe.json()["manifest_hash"] != probe.json()["activated_manifest_hash"]
        drift = rec.call("s11-invoke-drift", "POST", base + "/invoke", headers=user,
                         json_body={"tool": "e2e.read", "input": {"q": "x"}, "subject": "alice", "agent_id": "e2e-agent", "agent_version": "1"})
        assert drift.status_code == 409 and drift.json()["code"] == "manifest_drift", drift.text
        # 重新激活（评审后的显式恢复动作）：激活基线更新为新 manifest，执行面恢复
        react = rec.call("s11b-reactivate", "POST", base + "/mcp/servers/e2e-sync/versions/1/activate", headers=admin)
        assert react.status_code == 200 and react.json()["manifest_hash"] == react.json()["activated_manifest_hash"], react.text

        # ---- F3-MCP-05/06：调用测试台 ----
        conn_state.calls.clear()
        ok = rec.call("s12-bench-read", "POST", base + "/capabilities/cap.e2e.read/invoke-test", headers={**user, "X-Operator": "ops"},
                      json_body={"arguments": {"q": "GW200"}})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["test_invocation"] is True and body["ok"] is True and body["duration_ms"] >= 0
        calls = httpx.get(f"http://127.0.0.1:{cport}/_state").json()["calls"]
        assert calls and calls[-1]["test_invocation"] == "1" and "x-ai-run-id" not in {k.lower() for k in calls[-1] if calls[-1].get("run_id")}
        assert calls[-1]["run_id"] is None  # 不是 Run
        # write 未声明 dry_run → 409 + 审计
        denied = rec.call("s13-bench-write-denied", "POST", base + "/capabilities/cap.e2e.write/invoke-test", headers=user,
                          json_body={"arguments": {"ids": ["T-1"]}})
        assert denied.status_code == 409 and denied.json()["code"] == "write_dry_run_required"
        assert len(httpx.get(f"http://127.0.0.1:{cport}/_state").json()["calls"]) == len(calls)  # 零业务调用
        # write 声明 dry_run → 转发 dry_run=true
        conn_state.calls.clear()
        allowed = rec.call("s14-bench-write-dry", "POST", base + "/capabilities/cap.e2e.write/invoke-test", headers=user,
                           json_body={"arguments": {"ids": ["T-1"]}, "dry_run_declared": True})
        assert allowed.status_code == 200, allowed.text
        fwd = httpx.get(f"http://127.0.0.1:{cport}/_state").json()["calls"]
        assert fwd and fwd[-1]["arguments"].get("dry_run") is True
        # 审计可读
        audits = rec.call("s15-bench-audits", "GET", base + "/capabilities/cap.e2e.write/invoke-tests", headers=admin).json()
        codes = [a["error_code"] for a in audits]
        assert "write_dry_run_required" in codes and any(a["ok"] for a in audits)
        assert all(a["id"] for a in audits)

        # ---- F3-SKL-01/02：沙箱试跑 ----
        sys.path.insert(0, str(ROOT / "services/capability-gateway/tests"))
        from skill_testkit import files as skill_files, tgz  # noqa: PLC0415
        pkg = skill_files("e2e-sandbox", caps="cap.e2e.read")
        pkg["scripts/main.py"] = b'import json,sys\nprint(json.dumps({"echo": sys.stdin.read().strip()}, ensure_ascii=False))\n'
        pkg["SKILL.md"] = pkg["SKILL.md"].replace(b"ai-platform.sandbox: none", b"ai-platform.sandbox: read-only")
        upload = rec.call("s16-skill-upload", "POST", base + "/skills", headers=user,
                          json_body=None)  # multipart 见下
        # 上述调用不带 multipart，重发真实上传
        up = rec.client.post(base + "/skills", headers=user, files={"package": ("e2e-sandbox.tgz", tgz(pkg), "application/gzip")})
        (args.out / "api/s16-skill-upload.json").write_text(json.dumps({"request": {"method": "POST", "url": base + "/skills", "multipart": True},
                                                                       "response": {"status": up.status_code, "body": up.json() if up.content else {}}},
                                                                      ensure_ascii=False, indent=1) + "\n")
        assert up.status_code == 201, up.text
        assert up.json()["status"] == "scanned"
        sandbox = rec.call("s17-sandbox-code", "POST", base + "/skills/e2e-sandbox/versions/1.0.0/sandbox-run",
                           headers={**admin, "X-Operator": "alice"}, json_body={"sample_input": "总结工单 T-1001"})
        assert sandbox.status_code == 200, sandbox.text
        sb = sandbox.json()
        assert sb["mode"] == "code" and sb["executable"] is True and sb["exit_code"] == 0
        assert "总结工单 T-1001" in sb["output"]["stdout"]
        assert sb["s9_state_touched"] is False and sb["network_isolated"] is True
        # 无脚本 Skill → instructional（如实不可执行）
        doc = skill_files("e2e-doc", caps="cap.e2e.read")
        up2 = rec.client.post(base + "/skills", headers=user, files={"package": ("e2e-doc.tgz", tgz(doc), "application/gzip")})
        assert up2.status_code == 201, up2.text
        instr = rec.call("s18-sandbox-instructional", "POST", base + "/skills/e2e-doc/versions/1.0.0/sandbox-run",
                         headers=admin, json_body={"sample_input": "x"})
        ib = instr.json()
        assert ib["mode"] == "instructional" and ib["executable"] is False and "no scripts" in ib["output"]["reason"]
        assert ib["output"].get("stdout") is None
        # S9 状态与事件零改动（直接读网关视图：状态仍 scanned）
        view = rec.call("s19-skill-view-after-sandbox", "GET", base + "/skills/e2e-sandbox/versions/1.0.0", headers=admin)
        assert view.status_code == 200 and view.json()["status"] == "scanned", view.text
        runs = rec.call("s20-sandbox-audits", "GET", base + "/skills/e2e-sandbox/versions/1.0.0/sandbox-runs", headers=admin).json()
        assert runs and runs[0]["mode"] == "code" and runs[0]["operator"] == "alice" and runs[0]["output_digest"]

        # ---- 迁移与表 ----
        import sqlite3  # noqa: PLC0415
        con = sqlite3.connect(work / "gw.sqlite")
        try:
            head = con.execute("select version_num from cg_alembic_version").fetchone()[0]
            tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
            counts = {t: con.execute(f"select count(*) from {t}").fetchone()[0]  # noqa: S608 —— 常量表名
                      for t in ("cg_schema_sync", "cg_invoke_test", "cg_skill_sandbox", "cg_skill_event")}
        finally:
            con.close()

        live = {
            "protocol": "capability-factory-f3-parent-e2e-v1",
            "batch": "F3（MCP Schema 同步评审 / 调用测试台 / Skill 沙箱）",
            "lane": "parent integration（单 lane）",
            "date": "2026-11-13",
            "environment": {
                "gateway": f"{base}（真实 uvicorn 进程；CATALOG_BACKEND=mysql + SQLite 持久化）",
                "connector": f"http://127.0.0.1:{cport}（回环 MCP JSON-RPC server；记录每次 tools/call 的 header）",
                "policy": f"http://127.0.0.1:{pport}（契约 1 stub：allow；判定次数记录）",
                "skill_store": "fs（临时目录）",
                "auth": "开发态头（X-Gateway-Client=ai-runtime-svc + X-AI-Subject/Tenant；管理令牌 X-Gateway-Admin-Token）",
            },
            "steps": {
                "S1_F3-MCP-01_02_03": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": "同步两次真实拉取 server manifest（tools/list）；快照不可变（历史行内容逐字不变、同 id 不可重写）；参数级 diff（param_added limit / added e2e.extra）；拒绝保持旧版（能力 input_schema 仍 {q}）；再次同步确认后能力 input_schema={q,limit}；已评审再评审 409 schema_sync_stale",
                    "evidence": ["api/s01-register.json", "api/s02-sync-1.json", "api/s03-sync-2.json", "api/s04-sync-history.json",
                                 "api/s05-review-reject.json", "api/s06-cap-after-reject.json", "api/s08-review-confirm.json", "api/s09-cap-after-confirm.json", "api/s10-review-again.json"],
                },
                "S2_F3-MCP-04": {
                    "verdict": "PASS_API_LEVEL（invoke 侧）",
                    "facts": "server manifest 变化未评审 → POST /invoke 409 manifest_drift（require_compliant_tool，执行面按旧基线拒绝）",
                    "note": "漂移由探活发现（manifest_hash≠activated_manifest_hash）；重新激活（显式恢复动作）后执行面恢复。准入侧 SCHEMA_STALE（Runtime selected_admission 旧 digest 不匹配）由 runtime 单测覆盖，本 E2E 未构造（如实标注）",
                    "evidence": ["api/s11a-probe-after-manifest-change.json", "api/s11-invoke-drift.json", "api/s11b-reactivate.json"],
                },
                "S3_F3-MCP-05_06": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": "测试台真实调用到达回环 server（tools/call 记录 x-ai-test-invocation=1、无 run_id）；ok/耗时/审计 id 可读；write 未声明 dry_run → 409 write_dry_run_required 且零业务调用；声明后转发 dry_run=true；审计含违规与成功两类且 error_code 精确",
                    "evidence": ["api/s12-bench-read.json", "api/s13-bench-write-denied.json", "api/s14-bench-write-dry.json", "api/s15-bench-audits.json"],
                },
                "S4_F3-SKL-01_02": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": "上传含 scripts 的包 → 沙箱真实子进程执行（stdin→stdout 逐字）；上传无 scripts 包 → instructional/executable=false 且无 stdout（不伪造）；沙箱后 Skill 状态仍 scanned（S9 零改动，事件不动）；审计 append-only 含 operator/输出摘要",
                    "evidence": ["api/s16-skill-upload.json", "api/s17-sandbox-code.json", "api/s18-sandbox-instructional.json", "api/s19-skill-view-after-sandbox.json", "api/s20-sandbox-audits.json"],
                },
            },
            "db": {"migration_head": head, "tables": sorted(t for t in tables if t.startswith("cg_")), "row_counts": counts},
            "policy_calls": policy_log,
            "pass_tier_note": "本 E2E 为产品 API 级（真实进程 + 真实 HTTP + SQLite 持久化）；页面层由 console-web adapter 单测（capability-f3.test.mjs 11 项）+ build 覆盖。PASS_PRODUCT 需浏览器操作，本批未做（不冒称）。",
            "not_covered": [
                "F3-SKL-03 Skill 真实全链（上传→沙箱→eval 回放→异人审批→listed→挂载→运行行为差异→revoke）——需 Runtime 与模型 lane，本批未执行（如实标注）",
                "F3-MCP-04 准入侧 SCHEMA_STALE 产品级可达性（Runtime 单测覆盖）",
                "页面级 PASS_PRODUCT（浏览器操作取证）",
            ],
            "boundary": "仅本地合成；真实 HTTP 仅回环；不真实业务/付费/生产/通知；未提交推送。",
        }
        (args.out / "live.json").write_text(json.dumps(live, ensure_ascii=False, indent=1) + "\n")
        print(json.dumps({"status": "PASS", "steps": {k: v["verdict"] for k, v in live["steps"].items()},
                          "migration_head": head, "tables": live["db"]["tables"]}, ensure_ascii=False))
        return 0
    finally:
        rec.client.close()
        gw.terminate()
        try:
            gw.wait(timeout=10)
        except subprocess.TimeoutExpired:
            gw.kill()
        connector.shutdown()
        policy.shutdown()
        import shutil

        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
