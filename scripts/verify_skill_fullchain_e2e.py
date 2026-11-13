#!/usr/bin/env python3
"""F3-SKL-03 Skill 全链 E2E（API 级，单 lane）。

判据：docs/status/capability-factory-f3-criteria-b3-20261113.json 的 F3-SKL-03
（同对象一条链：录入 → 沙箱试跑 → eval 回放 → 双人审批（禁自批）→ listed → 挂载 Agent →
运行行为差异 → revoke 阴性；四阴性：自批 / 绕评测 / 复用旧 approval / revoke 后仍生效）。

真实进程组合（全部只绑 127.0.0.1，临时目录、临时 SQLite、临时签名密钥；不碰本机 dev stack）：
- 能力网关 uvicorn（CATALOG_BACKEND=mysql + SQLite 持久化；fs Skill 存储；ES256 签名私钥由本脚本生成）
- Runtime uvicorn（SQLite + 内置 InMemory 队列 / Worker；HARNESS=mock = 无模型执行器；TOOL_DISPATCH=gateway）
- 策略服务回环 stub（契约 1 `POST /authz/check-batch`，网关审批与 Runtime 闸口共用）
- Runtime 的 SKILL_TRUST_KEYS_FILE 由同一把网关签名私钥导出，验签链真实

每一步的请求/响应写入 ``api/*.json``，最终 ``live.json`` 给出 8 步判定与未覆盖项。

如实标注（不冒称）：
- 评测回执由本地合成链路提供（按包内 10 条 evals/cases.jsonl 逐条回执），**未接真实模型 / Console 评测回放**；
  网关侧复核（条数 / 用例覆盖 / 通过率重算 / 阈值）是真实的。
- 运行行为差异用 MockHarness（无模型）+ 渐进披露 `load_skill` 平台工具取证，不接真实 LLM 生成。
- 沙箱为本地合成隔离（子进程 + 禁网 shim + 超时强杀），非 docker / 非生产沙箱镜像（F3-SKL-01 已判）。

用法：``.venv/bin/python scripts/verify_skill_fullchain_e2e.py [--out DIR] [--keep]``
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
GATEWAY_SRC = ROOT / "services/capability-gateway/src"
RUNTIME_SRC = ROOT / "services/runtime/src"
DEFAULT_OUT = ROOT / "docs/evidence/weekly-builder-delivery-20261113/capability-factory-f3/skill-fullchain/parent-e2e"

ADMIN_TOKEN = "skl03-e2e-admin-token"  # noqa: S105 —— 本机回环 E2E 的管理令牌，非生产密钥
SKILL_NAME = "skl03-fullchain"
SKILL_VERSION = "1.0.0"
DOC_NAME = "skl03-doc"
MARKER = "SKL03-CHAIN-BODY-MARKER-7f3a"  # SKILL.md 正文唯一标记：只应经真实验签物化 + load_skill 出现
SANDBOX_MARKER = "SKL03-SANDBOX-OUTPUT-MARKER"
CASES = 10  # SKILL_EVAL_MIN_CASES 默认 10


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------- Skill 源包（未签名 tgz，直接上传给网关） ----------------
def cases_jsonl(n: int = CASES) -> bytes:
    lines = [
        {
            "id": f"c{i:02d}",
            "input": f"总结工单 T-{1000 + i}",
            "must_call": ["ticket.search"],
            "must_not_call": [],
            "contains": ["问题"],
            "data_class": "public",
        }
        for i in range(1, n + 1)
    ]
    return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines).encode()


def skill_md(name: str, *, sandbox: str, marker: str | None = None) -> bytes:
    body = "# 工单摘要\n\n先调用 `ticket.search` 检索工单（只读），再按下面的模板输出：\n\n- 问题：\n- 处理：\n"
    if marker:
        body += f"\n本技能的唯一标记：{marker}\n"
    return (
        "---\n"
        f"name: {name}\n"
        "description: 只读检索工单并按固定模板复述问题与处理\n"
        "metadata:\n"
        f'  version: "{SKILL_VERSION}"\n'
        '  ai-platform.capabilities: "cap.ticket.search"\n'
        "  ai-platform.risk-level: read\n"
        "  ai-platform.data-class: internal\n"
        f"  ai-platform.sandbox: {sandbox}\n"
        "---\n\n" + body
    ).encode()


def script_py() -> bytes:
    """沙箱入口：stdlib only，无网络 / 无子进程 / 无动态执行（过 bandit 与 remote_fetch 规则）。"""
    return (
        "import json\n"
        "import sys\n\n"
        f"MARKER = {SANDBOX_MARKER!r}\n"
        "text = sys.stdin.read().strip()\n"
        'print(json.dumps({"marker": MARKER, "echo": text, "length": len(text)}, ensure_ascii=False))\n'
    ).encode()


def package(name: str, *, with_scripts: bool, marker: str | None) -> dict[str, bytes]:
    files: dict[str, bytes] = {
        "SKILL.md": skill_md(name, sandbox="read-only" if with_scripts else "none", marker=marker),
        "evals/cases.jsonl": cases_jsonl(),
        "references/format.md": "# 模板\n- 问题：\n- 处理：\n".encode(),
    }
    if with_scripts:
        files["scripts/summarize.py"] = script_py()
    return files


def tgz(files: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, data in files.items():
            info = tarfile.TarInfo(path)
            info.size, info.mtime = len(data), 1700000000
            tar.addfile(info, BytesIO(data))
    return buf.getvalue()


# ---------------- 回环 MCP 连接器（提供能力登记所需的已探活 manifest） ----------------
def make_connector(port: int, calls: list[dict[str, Any]]) -> ThreadingHTTPServer:
    """最小 MCP JSON-RPC server：initialize / tools/list / tools/call。

    本 E2E 的 Skill 只声明 `ticket.search`（只读）；连接器仅用于让网关的 manifest 校验与
    Runtime 的目录读取有真实来源，Run 内的 load_skill 不走这里（平台工具在 Runtime 本地执行）。
    """

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:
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

        def do_POST(self) -> None:  # noqa: N802 —— http.server 协议
            length = int(self.headers.get("content-length") or 0)
            try:
                msg = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self._send(400, {"error": "bad json"})
                return
            method, rid = msg.get("method"), msg.get("id")
            if method == "initialize":
                self._send(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "result": {
                            "protocolVersion": "2025-06-18",
                            "capabilities": {},
                            "serverInfo": {"name": "skl03-ticket", "version": "1"},
                        },
                    },
                    {"mcp-session-id": "skl03-session-1"},
                )
            elif method == "notifications/initialized":
                self._send(202, {})
            elif method == "tools/list":
                self._send(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "result": {
                            "tools": [
                                {
                                    "name": "ticket.search",
                                    "description": "按关键字查询售后工单（只读）",
                                    "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
                                    "annotations": {"readOnlyHint": True},
                                }
                            ]
                        },
                    },
                )
            elif method == "tools/call":
                params = msg.get("params") or {}
                calls.append({"tool": params.get("name"), "arguments": params.get("arguments")})
                self._send(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "result": {"content": [{"type": "text", "text": json.dumps({"ok": True}, ensure_ascii=False)}], "isError": False},
                    },
                )
            else:
                self._send(400, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "unknown method"}})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------- 策略服务回环 stub（契约 1） ----------------
def make_policy(port: int, log: list[dict[str, Any]]) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:
            return

        def do_POST(self) -> None:  # noqa: N802 —— http.server 协议
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            reqs = body.get("requests") or []
            log.append({"path": self.path, "count": len(reqs), "actions": [r.get("action") for r in reqs]})
            payload = {
                "results": [{"decision": "allow", "policy_ids": ["skl03-stub"], "reason": None} for _ in reqs],
                "engine": "skl03-stub",
                "policy_version": "1",
            }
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
        self.client = httpx.Client(timeout=120)

    def _write(self, name: str, payload: dict[str, Any]) -> None:
        (self.dir / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")

    def call(
        self,
        name: str,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        r = self.client.request(method, url, headers=headers, json=json_body, params=params)
        try:
            body: Any = r.json()
        except ValueError:
            body = {"_raw": r.text[:800]}
        self._write(
            name,
            {
                "request": {"method": method, "url": url, "params": params, "body": json_body},
                "response": {"status": r.status_code, "body": body},
            },
        )
        return r

    def upload(self, name: str, url: str, headers: dict[str, str], filename: str, data: bytes) -> httpx.Response:
        r = self.client.post(url, headers=headers, files={"package": (filename, data, "application/gzip")})
        try:
            body: Any = r.json()
        except ValueError:
            body = {"_raw": r.text[:800]}
        self._write(
            name,
            {
                "request": {"method": "POST", "url": url, "multipart": {"field": "package", "filename": filename, "bytes": len(data)}},
                "response": {"status": r.status_code, "body": body},
            },
        )
        return r

    def note(self, name: str, payload: dict[str, Any]) -> None:
        self._write(name, payload)


def wait_health(client: httpx.Client, url: str, label: str, log: Path, timeout_s: float = 90.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if client.get(url + "/healthz", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.4)
    tail = ""
    if log.exists():
        tail = "\n".join(log.read_text(errors="replace").splitlines()[-40:])
    raise RuntimeError(f"{label} did not become healthy at {url}\n--- {label} log tail ---\n{tail}")


def events_of_type(events: list[dict[str, Any]], wanted: str) -> list[dict[str, Any]]:
    return [e for e in events if e.get("type") == wanted]


def assembled_of(events: list[dict[str, Any]]) -> dict[str, Any]:
    found = events_of_type(events, "context.assembled")
    assert len(found) == 1, f"expected exactly one context.assembled, got {len(found)}"
    return found[0]["payload"]


def tool_call_of(events: list[dict[str, Any]], tool: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """按工具名取 (tool.requested, tool.result)：TOOL_RESULT 只带 call_id，必须经 call_id 绑定。"""
    requested = [e["payload"] for e in events_of_type(events, "tool.requested") if e["payload"].get("tool") == tool]
    assert len(requested) == 1, f"expected exactly one tool.requested for {tool}, got {len(requested)}"
    call_id = requested[0]["call_id"]
    results = [e["payload"] for e in events_of_type(events, "tool.result") if e["payload"].get("call_id") == call_id]
    assert len(results) == 1, f"expected exactly one tool.result for {tool} (call {call_id}), got {len(results)}"
    return requested[0], results[0]


def partition_tokens(payload: dict[str, Any], name: str) -> int:
    """context.assembled.partitions.<name>.tokens（未出现的分区计 0）。"""
    value = (payload.get("partitions") or {}).get(name) or {}
    tokens = value.get("tokens")
    return int(tokens) if isinstance(tokens, int | float) else 0


def sqlite_rows(path: Path, sql: str) -> list[tuple[Any, ...]]:
    con = sqlite3.connect(path)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--keep", action="store_true", help="保留临时目录（排障）")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    work = Path(tempfile.mkdtemp(prefix="skl03-e2e-"))
    gw_log, rt_log = args.out / "gateway.log", args.out / "runtime.log"
    cport, pport, gport, rport = free_port(), free_port(), free_port(), free_port()
    policy_log: list[dict[str, Any]] = []
    connector_calls: list[dict[str, Any]] = []
    policy = make_policy(pport, policy_log)
    connector = make_connector(cport, connector_calls)
    rec = Recorder(args.out)
    gateway_base = f"http://127.0.0.1:{gport}"
    runtime_base = f"http://127.0.0.1:{rport}"
    gw: subprocess.Popen[bytes] | None = None
    rt: subprocess.Popen[bytes] | None = None

    # ---- 签名私钥 + Runtime 信任公钥（同一把 key，验签链真实） ----
    key = ec.generate_private_key(ec.SECP256R1())
    signing_pem = work / "skill-signing.pem"
    signing_pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    sys.path.insert(0, str(GATEWAY_SRC))
    from capability_gateway import skill_sign  # noqa: PLC0415 —— 仅在生成本机测试密钥时使用

    trust_file = work / "trust.jwks.json"
    trust_file.write_text(json.dumps(skill_sign.jwks(key), ensure_ascii=False), encoding="utf-8")

    # 网关 / Runtime 的调用头（开发态：X-Gateway-Client + X-AI-Subject/Tenant；审批人必须异人）
    # 上传与吊销端点在网关带 require_gateway_admin 依赖，故提交人 / 审批人身份同时携带管理令牌。
    SERVICE = {"X-Gateway-Client": "ai-runtime-svc", "X-AI-Tenant": "default"}
    admin = {"X-Gateway-Admin-Token": ADMIN_TOKEN}
    alice = {**SERVICE, **admin, "X-AI-Subject": "alice"}  # 提交人
    bob = {**SERVICE, **admin, "X-AI-Subject": "bob"}  # 审批人（异人）
    runtime_user = {"X-AI-Subject": "agent-user", "X-AI-Tenant": "default"}

    gw_env = {
        **os.environ,
        "PYTHONPATH": str(GATEWAY_SRC),
        "PYTHONDONTWRITEBYTECODE": "1",
        "GATEWAY_ENV": "dev",
        "CATALOG_BACKEND": "mysql",
        "GATEWAY_DATABASE_URL": f"sqlite+aiosqlite:///{work}/gateway.sqlite",
        "GATEWAY_ADMIN_TOKEN": ADMIN_TOKEN,
        "POLICY_URL": f"http://127.0.0.1:{pport}",
        "SKILL_STORE": "fs",
        "SKILL_FS_DIR": str(work / "skill-store"),
        "SKILL_SIGNING_KEY_FILE": str(signing_pem),
        "GATEWAY_PROBE_INTERVAL_S": "3600",
    }
    rt_env = {
        **os.environ,
        "PYTHONPATH": str(RUNTIME_SRC),
        "PYTHONDONTWRITEBYTECODE": "1",
        "RUNTIME_ENV": "dev",
        "AUTH_REQUIRED": "false",
        "HARNESS": "mock",
        "TOOL_DISPATCH": "gateway",
        "DATABASE_URL": f"sqlite+aiosqlite:///{work}/runtime.sqlite",
        "WORKSPACE_DIR": str(work / "runtime-workspace"),
        "CAPABILITY_GATEWAY_URL": gateway_base,
        "POLICY_URL": f"http://127.0.0.1:{pport}",
        "SKILLS_DIR": str(work / "runtime-skills"),
        "SKILL_TRUST_KEYS_FILE": str(trust_file),
        "SKILL_REVOCATION_TTL_S": "0",  # 吊销即时可见（本 E2E 不做缓存等待）
        "PUBLISH_CHECK_MODEL_ALIAS": "false",  # mock harness 不经模型网关
        "RUNTIME_REINDEX_POLL_S": "0",
        "REAPER_S": "3600",
    }

    try:
        gw = subprocess.Popen(  # noqa: S603 —— 固定参数的本地 uvicorn 进程，不含外部输入
            [
                sys.executable,
                "-m",
                "uvicorn",
                "capability_gateway.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(gport),
                "--log-level",
                "warning",
            ],
            env=gw_env,
            cwd=work,
            stdout=gw_log.open("wb"),
            stderr=subprocess.STDOUT,
        )
        wait_health(rec.client, gateway_base, "gateway", gw_log)
        rt = subprocess.Popen(  # noqa: S603 —— 固定参数的本地 uvicorn 进程，不含外部输入
            [sys.executable, "-m", "uvicorn", "runtime.main:app", "--host", "127.0.0.1", "--port", str(rport), "--log-level", "warning"],
            env=rt_env,
            cwd=work,
            stdout=rt_log.open("wb"),
            stderr=subprocess.STDOUT,
        )
        wait_health(rec.client, runtime_base, "runtime", rt_log, timeout_s=180.0)

        # ============ 0. 目录前置：回环连接器 + 只读能力（mysql 后端不自动播种 SEED） ============
        reg = rec.call(
            "00a-register-connector",
            "POST",
            gateway_base + "/mcp/servers",
            headers=admin,
            json_body={
                "name": "skl03-ticket",
                "endpoint": f"http://127.0.0.1:{cport}",
                "protocol": "streamable-http",
                "system": "ticket",
                "version": "1",
            },
        )
        assert reg.status_code == 201, reg.text
        assert reg.json()["status"] == "active", reg.text  # 登记即探活 + 规范校验通过才激活
        seed = rec.call(
            "00b-seed-capability",
            "POST",
            gateway_base + "/capabilities",
            headers=admin,
            json_body={
                "id": "cap.ticket.search",
                "name": "ticket.search",
                "description": "按关键字查询售后工单（只读）",
                "type": "mcp_tool",
                "risk_level": "read",
                "data_class": "internal",
                "system": "ticket",
                "connector": "skl03-ticket",
                "input_schema": {"type": "object", "properties": {"q": {"type": "string"}}},
            },
        )
        assert seed.status_code in (200, 201), seed.text
        assert seed.json().get("status") in (None, "published"), seed.text

        # ============ 1. 录入：真实 multipart 上传 + 服务端扫描 ============
        primary = package(SKILL_NAME, with_scripts=True, marker=MARKER)
        up = rec.upload("01-upload-primary", gateway_base + "/skills", alice, f"{SKILL_NAME}.tgz", tgz(primary))
        assert up.status_code == 201, up.text
        assert up.json()["status"] == "scanned", up.text
        assert up.json()["name"] == SKILL_NAME and up.json()["version"] == SKILL_VERSION

        dup = rec.upload("02-upload-duplicate", gateway_base + "/skills", alice, f"{SKILL_NAME}.tgz", tgz(primary))
        assert dup.status_code == 409 and dup.json()["code"] == "version_exists", dup.text

        view = rec.call("03-skill-view-scanned", "GET", f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}", headers=alice)
        assert view.status_code == 200 and view.json()["status"] == "scanned", view.text
        body_view = view.json()
        assert MARKER in body_view["skill_md"], "scanned view must expose the package SKILL.md for replay"
        assert len(body_view["eval_cases"]) == CASES
        assert body_view["scan_report"]["passed"] is True

        # ============ 2. 沙箱试跑（code 态真实执行 + 重复对照 + 指令态包） ============
        sample = "总结工单 T-1001"
        sb1 = rec.call(
            "04-sandbox-code-run1",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/sandbox-run",
            headers={**admin, "X-Operator": "alice"},
            json_body={"sample_input": sample},
        )
        assert sb1.status_code == 200, sb1.text
        s1 = sb1.json()
        assert s1["mode"] == "code" and s1["executable"] is True and s1["exit_code"] == 0, s1
        out1 = json.loads(s1["output"]["stdout"])
        assert out1["marker"] == SANDBOX_MARKER and out1["echo"] == sample, out1
        assert s1["duration_ms"] >= 0 and s1["s9_state_touched"] is False and s1["network_isolated"] is True

        sb2 = rec.call(
            "05-sandbox-code-run2-repeat",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/sandbox-run",
            headers={**admin, "X-Operator": "alice"},
            json_body={"sample_input": sample},
        )
        s2 = sb2.json()
        assert s2["output"]["stdout"] == s1["output"]["stdout"], "same package + same sample must be reproducible"

        still = rec.call(
            "06-skill-status-after-sandbox",
            "GET",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}",
            headers=alice,
        )
        assert still.json()["status"] == "scanned", "sandbox must not move the S9 state machine"
        runs = rec.call(
            "07-sandbox-audits",
            "GET",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/sandbox-runs",
            headers=admin,
        ).json()
        assert len(runs) >= 2 and all(r["mode"] == "code" for r in runs)
        assert runs[0]["operator"] == "alice" and runs[0]["output_digest"] and runs[0]["duration_ms"] >= 0

        # 指令态（无 scripts 的包）：如实 executable=false，不伪造输出
        doc_pkg = package(DOC_NAME, with_scripts=False, marker=None)
        up_doc = rec.upload("08-upload-doc-only", gateway_base + "/skills", alice, f"{DOC_NAME}.tgz", tgz(doc_pkg))
        assert up_doc.status_code == 201 and up_doc.json()["status"] == "scanned", up_doc.text
        sb_doc = rec.call(
            "09-sandbox-instructional",
            "POST",
            f"{gateway_base}/skills/{DOC_NAME}/versions/{SKILL_VERSION}/sandbox-run",
            headers={**admin, "X-Operator": "alice"},
            json_body={"sample_input": "x"},
        ).json()
        assert sb_doc["mode"] == "instructional" and sb_doc["executable"] is False, sb_doc
        assert sb_doc["output"].get("stdout") is None and "no scripts" in sb_doc["output"]["reason"]

        # ============ 3. 评测回执（既有链 gate 复核；回放来源=本地合成，见 live.json not_covered） ============
        wrong = rec.call(
            "10-eval-receipt-mismatch",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/eval-result",
            headers={**SERVICE, "X-Gateway-Client": "console-api"},
            json_body={
                "run_ref": "local-synthetic:run-0",
                "pass_rate": 0.9,
                "items": [{"id": f"c{i:02d}", "passed": True} for i in range(1, CASES + 1)],
            },
        )
        assert wrong.status_code == 409 and wrong.json()["code"] == "eval_inconsistent", wrong.text

        ev = rec.call(
            "11-eval-result",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/eval-result",
            headers={**SERVICE, "X-Gateway-Client": "console-api"},
            json_body={
                "run_ref": "local-synthetic:skl03-run-0001",
                "pass_rate": 1.0,
                "items": [{"id": f"c{i:02d}", "passed": True} for i in range(1, CASES + 1)],
            },
        )
        assert ev.status_code == 200, ev.text
        evaluated = ev.json()
        assert evaluated["status"] == "evaluated" and evaluated["eval"]["pass_rate"] == 1.0
        assert evaluated["eval"]["run_ref"].startswith("local-synthetic:")

        # 反例：跳过评测直接审批（doc 包仍 scanned）→ 409
        skip_eval = rec.call(
            "12-approve-without-eval",
            "POST",
            f"{gateway_base}/skills/{DOC_NAME}/versions/{SKILL_VERSION}/approve",
            headers=bob,
        )
        assert skip_eval.status_code == 409 and skip_eval.json()["code"] == "invalid_state", skip_eval.text

        # ============ 4. 双人审批：自批必拒（403）+ 异人审批 ============
        self_approve = rec.call(
            "13-approve-self",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/approve",
            headers=alice,
        )
        assert self_approve.status_code == 403 and self_approve.json()["code"] == "self_approval_forbidden", self_approve.text

        approved = rec.call(
            "14-approve-by-other-reviewer",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/approve",
            headers=bob,
        )
        assert approved.status_code == 200, approved.text
        listed = approved.json()
        assert listed["status"] == "listed" and listed["reviewed_by"] == "bob"
        manifest_sha = listed["manifest_sha256"]
        assert isinstance(manifest_sha, str) and len(manifest_sha) == 64
        assert listed["manifest"]["reviewed_by"] == "bob" and listed["manifest"]["signed_at"]
        assert listed["manifest"]["eval"]["pass_rate"] == 1.0

        # 反例：复用旧 approval（重复审批已 listed 的版本）→ 409
        reuse = rec.call(
            "15-approve-reuse-after-listed",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/approve",
            headers=bob,
        )
        assert reuse.status_code == 409 and reuse.json()["code"] == "invalid_state", reuse.text

        # resolve：声明能力 ⊄ tools ∪ discovery_scope → 409；授全 → lock 绑定 manifest_sha256
        denied = rec.call(
            "16-resolve-capability-denied",
            "POST",
            gateway_base + "/skills/resolve",
            headers=SERVICE,
            json_body={
                "agent_id": "skl03-mounted",
                "tenant": "default",
                "skills": [{"name": SKILL_NAME, "version": SKILL_VERSION}],
                "tools": [],
                "discovery_scope": [],
            },
        )
        assert denied.status_code == 409 and denied.json()["code"] == "capability_not_granted", denied.text

        resolved = rec.call(
            "17-resolve-lock",
            "POST",
            gateway_base + "/skills/resolve",
            headers=SERVICE,
            json_body={
                "agent_id": "skl03-mounted",
                "tenant": "default",
                "skills": [{"name": SKILL_NAME, "version": SKILL_VERSION}],
                "tools": ["ticket.search"],
                "discovery_scope": [],
            },
        )
        assert resolved.status_code == 200, resolved.text
        lock = resolved.json()["lock"]
        assert lock == [{"name": SKILL_NAME, "version": SKILL_VERSION, "manifest_sha256": manifest_sha}], lock
        assert resolved.json()["risk_level"] == "read"

        # ============ 5/6. 挂载到 Agent（Runtime 真发布冻结 skills_lock）+ 运行行为差异 ============
        cfg = {"tools": ["ticket.search"], "skills_mode": "progressive"}
        created = rec.call(
            "18-agent-create-mounted",
            "POST",
            runtime_base + "/admin/agents",
            headers=runtime_user,
            json_body={
                "agent_id": "skl03-mounted",
                "version": "1",
                "tenant_id": "default",
                "system_prompt": "你是工单助手。",
                "config": dict(cfg, skills=[{"name": SKILL_NAME, "version": SKILL_VERSION}]),
            },
        )
        assert created.status_code == 201, created.text
        control = rec.call(
            "19-agent-create-control",
            "POST",
            runtime_base + "/admin/agents",
            headers=runtime_user,
            json_body={
                "agent_id": "skl03-control",
                "version": "1",
                "tenant_id": "default",
                "system_prompt": "你是工单助手。",
                "config": dict(cfg, skills=[]),
            },
        )
        assert control.status_code == 201, control.text

        pub_mounted = rec.call(
            "20-agent-publish-mounted",
            "POST",
            runtime_base + "/admin/agents/skl03-mounted/versions/1/publish",
            headers=runtime_user,
            json_body={"eval_passed": True},
        )
        assert pub_mounted.status_code == 200, pub_mounted.text
        assert pub_mounted.json()["skills_lock"] == lock, pub_mounted.text
        pub_control = rec.call(
            "21-agent-publish-control",
            "POST",
            runtime_base + "/admin/agents/skl03-control/versions/1/publish",
            headers=runtime_user,
            json_body={"eval_passed": True},
        )
        assert pub_control.status_code == 200 and pub_control.json().get("skills_lock") == [], pub_control.text

        def run(agent: str, name: str) -> tuple[str, list[dict[str, Any]]]:
            r = rec.call(
                name,
                "POST",
                runtime_base + "/v1/messages",
                headers=runtime_user,
                json_body={
                    "agent_id": agent,
                    "messages": [{"role": "user", "content": f'!tool load_skill {{"name":"{SKILL_NAME}"}}'}],
                    "stream": False,
                },
            )
            assert r.status_code == 200, r.text
            run_id = r.json()["run_id"]
            evs = rec.call(f"{name}-events", "GET", f"{runtime_base}/v1/runs/{run_id}/events", headers=runtime_user)
            assert evs.status_code == 200, evs.text
            return run_id, evs.json()

        mounted_run, mounted_events = run("skl03-mounted", "22-run-mounted")
        control_run, control_events = run("skl03-control", "23-run-control")

        mounted_ctx = assembled_of(mounted_events)
        control_ctx = assembled_of(control_events)
        assert mounted_ctx["skills_lock"] == lock and mounted_ctx["skills"] == [SKILL_NAME], mounted_ctx
        assert control_ctx["skills"] == [] and control_ctx.get("skills_lock") == [], control_ctx

        mounted_load_req, mounted_load = tool_call_of(mounted_events, "load_skill")
        assert mounted_load["status"] == "ok", mounted_load
        assert MARKER in mounted_load["output"]["content"], "mounted run must read the real signed SKILL.md"
        assert mounted_load["skill"]["manifest_sha256"] == manifest_sha
        assert mounted_load_req["tool"] == "load_skill"

        control_load_req, control_load = tool_call_of(control_events, "load_skill")
        assert control_load["status"] == "error", "control agent has no skill, so load_skill must not succeed"
        assert MARKER not in json.dumps(control_load, ensure_ascii=False)

        mounted_skills_tokens = partition_tokens(mounted_ctx, "skills")
        control_skills_tokens = partition_tokens(control_ctx, "skills")
        assert mounted_skills_tokens > 0, mounted_ctx["partitions"]
        assert control_skills_tokens == 0, control_ctx["partitions"]
        assert mounted_ctx["request_sha256"] != control_ctx["request_sha256"]
        rec.note(
            "24-behavior-diff",
            {
                "what": "同一问题（!tool load_skill）在挂载 / 未挂载两个 Agent 版本上的可观测差异（取自 Run 事件日志，非配置断言）",
                "mounted": {
                    "run_id": mounted_run,
                    "agent_id": "skl03-mounted",
                    "skills_lock": mounted_ctx["skills_lock"],
                    "skills": mounted_ctx["skills"],
                    "skills_partition_estimated_tokens": mounted_skills_tokens,
                    "request_sha256": mounted_ctx["request_sha256"],
                    "load_skill_status": mounted_load["status"],
                    "load_skill_output_contains_skill_body_marker": MARKER in json.dumps(mounted_load["output"], ensure_ascii=False),
                    "load_skill_manifest_sha256": mounted_load["skill"]["manifest_sha256"],
                },
                "control": {
                    "run_id": control_run,
                    "agent_id": "skl03-control",
                    "skills_lock": control_ctx.get("skills_lock"),
                    "skills": control_ctx["skills"],
                    "skills_partition_estimated_tokens": control_skills_tokens,
                    "request_sha256": control_ctx["request_sha256"],
                    "load_skill_status": control_load["status"],
                    "load_skill_output": control_load["output"],
                },
                "conclusion": (
                    "挂载版本真实物化并验签了 listed 包（manifest_sha256 对账），Run 内 load_skill 返回签名 SKILL.md 正文；"
                    "未挂载版本无 skills_lock、无技能正文、load_skill 为 unknown tool。差异不是 config.skills 字段本身。"
                ),
            },
        )

        # ============ 7. revoke 阴性 ============
        revoked = rec.call(
            "25-revoke",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/revoke",
            headers={**admin, **alice},
            json_body={"reason": "F3-SKL-03 E2E revoke negative"},
        )
        assert revoked.status_code == 200 and revoked.json()["status"] == "revoked", revoked.text
        assert revoked.json()["revoked_at"], revoked.text

        pkg_after = rec.call(
            "26-package-after-revoke",
            "GET",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/package",
            headers=SERVICE,
        )
        assert pkg_after.status_code == 410 and pkg_after.json()["code"] == "skill_revoked", pkg_after.text

        revocations = rec.call("27-revocations-list", "GET", gateway_base + "/skills/revocations", headers=SERVICE)
        assert revocations.status_code == 200
        assert any(
            r["name"] == SKILL_NAME and r["version"] == SKILL_VERSION and r["manifest_sha256"] == manifest_sha
            for r in revocations.json()["revoked"]
        )

        revoked_run, revoked_events = run("skl03-mounted", "28-run-after-revoke")
        blob = json.dumps(revoked_events, ensure_ascii=False)
        assert "SKILL_REVOKED" in blob, "a Run on a mounted agent must fail closed once the skill is revoked"
        assert MARKER not in blob, "revoked skill body must not reach the Run"
        assert not [e for e in revoked_events if e.get("type") == "tool.result"], "no tool execution after revocation"

        retained = rec.call("29-earlier-run-events-retained", "GET", f"{runtime_base}/v1/runs/{mounted_run}/events", headers=runtime_user)
        assert retained.status_code == 200
        assert MARKER in json.dumps(retained.json(), ensure_ascii=False), "pre-revoke Run evidence must remain readable"

        # 反例：脱离预审阶段后沙箱不可用（listed/revoked 走正式链）
        sb_late = rec.call(
            "30-sandbox-after-revoke",
            "POST",
            f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}/sandbox-run",
            headers=admin,
            json_body={"sample_input": sample},
        )
        assert sb_late.status_code == 409 and sb_late.json()["code"] == "sandbox_unavailable", sb_late.text

        # ============ 8. 权威行 / 事件序列 / 迁移零改动的读回 ============
        cols = "status, manifest_sha256, submitted_by, reviewed_by, eval_items, eval_pass_rate"
        gw_rows = sqlite_rows(
            work / "gateway.sqlite",
            f"select {cols} from cg_skill_version where name='{SKILL_NAME}'",  # noqa: S608 —— 常量表名与固定列
        )
        assert len(gw_rows) == 1, gw_rows
        status, db_sha, submitted_by, reviewed_by, eval_items, eval_pass_rate = gw_rows[0]
        assert status == "revoked" and db_sha == manifest_sha and submitted_by == "alice" and reviewed_by == "bob"
        assert eval_items == CASES and abs((eval_pass_rate or 0) - 1.0) < 1e-9
        event_seq = [
            r[0]
            for r in sqlite_rows(
                work / "gateway.sqlite",
                f"select event from cg_skill_event where name='{SKILL_NAME}' order by id",  # noqa: S608 —— 常量表名
            )
        ]
        assert event_seq == ["submitted", "scanned", "evaluated", "approved", "listed", "revoked"], event_seq
        rec.note(
            "31-gateway-authority-rows",
            {
                "cg_skill_version": {
                    "status": status,
                    "manifest_sha256": db_sha,
                    "submitted_by": submitted_by,
                    "reviewed_by": reviewed_by,
                    "eval_items": eval_items,
                    "eval_pass_rate": eval_pass_rate,
                },
                "cg_skill_event_sequence": event_seq,
                "sandbox_audits_rows": sqlite_rows(
                    work / "gateway.sqlite",
                    f"select count(*) from cg_skill_sandbox where name='{SKILL_NAME}'",  # noqa: S608 —— 常量表名
                )[0][0],
            },
        )
        rt_rows = sqlite_rows(
            work / "runtime.sqlite",
            "select agent_id, version, status, skills_lock from t_agent_version"
            " where agent_id in ('skl03-mounted','skl03-control') order by agent_id",
        )
        rec.note("32-runtime-version-locks", {"t_agent_version": [list(r) for r in rt_rows]})
        locks = {row[0]: json.loads(row[3]) for row in rt_rows}
        assert locks["skl03-control"] == [] and locks["skl03-mounted"] == lock, locks
        assert {row[0]: row[2] for row in rt_rows} == {"skl03-control": "published", "skl03-mounted": "published"}

        status_after = rec.call(
            "33-skill-final-view", "GET", f"{gateway_base}/skills/{SKILL_NAME}/versions/{SKILL_VERSION}", headers=alice
        ).json()
        assert status_after["status"] == "revoked" and status_after["manifest_sha256"] == manifest_sha

        # 同源对账：同一 name@version + 同一 manifest_sha256 贯穿各环节（不拼凑不同对象）
        bindings = {
            "gateway_listed_manifest_sha256": listed["manifest_sha256"],
            "gateway_resolve_lock": lock,
            "runtime_frozen_skills_lock": mounted_ctx["skills_lock"],
            "run_context_assembled_lock": mounted_ctx["skills_lock"],
            "run_tool_result_skill_manifest_sha256": mounted_load["skill"]["manifest_sha256"],
            "gateway_authority_row_manifest_sha256": db_sha,
            "final_revoked_view_manifest_sha256": status_after["manifest_sha256"],
        }
        flat = {
            "gateway_listed": listed["manifest_sha256"],
            "resolve": resolved.json()["lock"][0]["manifest_sha256"],
            "runtime_lock": mounted_ctx["skills_lock"][0]["manifest_sha256"],
            "run_tool_result": mounted_load["skill"]["manifest_sha256"],
            "authority_row": db_sha,
            "final_view": status_after["manifest_sha256"],
        }
        assert len(set(flat.values())) == 1 and set(flat.values()) == {manifest_sha}, flat
        rec.note(
            "34-cross-source-binding",
            {
                "name": SKILL_NAME,
                "version": SKILL_VERSION,
                "manifest_sha256": manifest_sha,
                "bindings": bindings,
                "flat_digest_check": flat,
                "conclusion": (
                    "网关 listed 行 / resolve lock / Runtime 冻结 skills_lock / Run context.assembled / Run 内 load_skill /"
                    " 权威行 / 终态视图绑定同一 name@version 与同一 manifest_sha256；链中没有切换对象。"
                ),
            },
        )

        live = {
            "protocol": "capability-factory-f3-skill-fullchain-e2e-v1",
            "criteria": "F3-SKL-03（docs/status/capability-factory-f3-criteria-b3-20261113.json）",
            "scenario": "F3-S10",
            "lane": "F3-SKL-03（唯一作者：scripts/verify_skill_fullchain_e2e.py + 本目录证据）",
            "date": "2026-11-13",
            "object": {
                "name": SKILL_NAME,
                "version": SKILL_VERSION,
                "manifest_sha256": manifest_sha,
                "submitted_by": "alice",
                "reviewed_by": "bob",
            },
            "environment": {
                "gateway": (
                    f"{gateway_base}（真实 uvicorn 进程；CATALOG_BACKEND=mysql + SQLite 持久化；签名私钥为本脚本生成的临时 ES256 key）"
                ),
                "runtime": (
                    f"{runtime_base}（真实 uvicorn 进程；SQLite；RUNTIME_ROLE=all 内置 Worker；"
                    "HARNESS=mock；TOOL_DISPATCH=gateway；SKILL_TRUST_KEYS_FILE=同一把 key 的 JWKS）"
                ),
                "policy": (
                    f"http://127.0.0.1:{pport}（契约 1 stub：allow；网关审批与 Runtime 闸口共用同一 stub。"
                    f"本链只触发 {len(policy_log)} 次判定：approve_skill；"
                    "load_skill 是 Runtime 平台工具，闸口前拦截、不走 /invoke）"
                ),
                "auth": ("开发态头（X-Gateway-Client=ai-runtime-svc / X-AI-Subject=alice|bob / 管理令牌）；Runtime AUTH_REQUIRED=false"),
                "model": "无模型（HARNESS=mock；评测回执为本地合成，见 not_covered）",
            },
            "steps": {
                "1_录入": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        "真实 multipart 上传 → 服务端扫描 passed → 201 scanned；"
                        f"同 name@version 重复上传 409 version_exists；scanned 视图带 SKILL.md 与 {CASES} 条用例"
                    ),
                    "evidence": [
                        "api/01-upload-primary.json",
                        "api/02-upload-duplicate.json",
                        "api/03-skill-view-scanned.json",
                    ],
                },
                "2_沙箱试跑": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        "scripts/summarize.py 在隔离子进程真实执行（stdin→stdout 逐字，含唯一标记）；"
                        "同包同样例重复运行输出完全一致；无 scripts 的包 instructional/executable=false 且无 stdout；"
                        "每次运行均留 append-only 审计（operator/mode/output_digest/duration_ms）；沙箱后状态仍 scanned"
                    ),
                    "evidence": [
                        "api/04-sandbox-code-run1.json",
                        "api/05-sandbox-code-run2-repeat.json",
                        "api/06-skill-status-after-sandbox.json",
                        "api/07-sandbox-audits.json",
                        "api/08-upload-doc-only.json",
                        "api/09-sandbox-instructional.json",
                    ],
                },
                "3_eval回放": {
                    "verdict": "PASS_API_LEVEL（网关复核真实；回执来源=本地合成）",
                    "facts": (
                        "eval-result 被网关按源包复核（用例覆盖 / 通过率重算 / 阈值）；"
                        f"伪造 pass_rate 0.9 与 items 不一致 → 409 eval_inconsistent；正确回执 → evaluated(1.0, {CASES} 条)"
                    ),
                    "limit": "回执由本地合成链路提供，未接真实模型 / Console 评测回放（见 not_covered）",
                    "evidence": ["api/10-eval-receipt-mismatch.json", "api/11-eval-result.json"],
                },
                "4_双人审批": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        "提交人 alice 自批 → 403 self_approval_forbidden（网关本地拒绝，先于策略）；"
                        "异人 bob → 策略 allow → 签名 approved+listed（同一次写入两条事件）；"
                        "重复审批 → 409 invalid_state；未评测版本审批 → 409 invalid_state"
                    ),
                    "evidence": [
                        "api/13-approve-self.json",
                        "api/14-approve-by-other-reviewer.json",
                        "api/15-approve-reuse-after-listed.json",
                        "api/12-approve-without-eval.json",
                    ],
                },
                "5_listed": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        f"listed + 平台 ES256 签名（kid/mfa）+ manifest_sha256={manifest_sha[:16]}…；"
                        "清单含 reviewed_by/signed_at/eval，authority 行读回一致"
                    ),
                    "evidence": ["api/14-approve-by-other-reviewer.json", "api/31-gateway-authority-rows.json"],
                },
                "6_挂载与运行差异": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        "Runtime 发布经网关 /skills/resolve 冻结 skills_lock（manifest_sha256 与 listed 行一致）；"
                        "挂载版本 Run 的 context.assembled 含 skills_lock 与 skills 分区、"
                        "load_skill 返回真实签名 SKILL.md（含正文标记）；"
                        "未挂载版本同问无 skills_lock、skills 分区为 0、load_skill=unknown tool；两次 request_sha256 不同"
                    ),
                    "evidence": [
                        "api/17-resolve-lock.json",
                        "api/20-agent-publish-mounted.json",
                        "api/21-agent-publish-control.json",
                        "api/22-run-mounted.json",
                        "api/22-run-mounted-events.json",
                        "api/23-run-control.json",
                        "api/23-run-control-events.json",
                        "api/24-behavior-diff.json",
                        "api/32-runtime-version-locks.json",
                    ],
                },
                "7_revoke阴性": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        "revoke → revoked；包下载 410 skill_revoked；吊销列表含该 manifest_sha256；"
                        "已挂 Agent 新 Run 以 SKILL_REVOKED 失败关闭且无 tool.result、技能正文不出现；"
                        "revoke 前 Run 事件仍可读"
                    ),
                    "evidence": [
                        "api/25-revoke.json",
                        "api/26-package-after-revoke.json",
                        "api/27-revocations-list.json",
                        "api/28-run-after-revoke.json",
                        "api/28-run-after-revoke-events.json",
                        "api/29-earlier-run-events-retained.json",
                    ],
                },
                "8_反例与阴性": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        "自批 403；未评测审批 409；复用旧 approval 409；声明能力未授权 resolve 409 capability_not_granted；"
                        "重复上传 409；评审后沙箱 409 sandbox_unavailable（沙箱不可绕入正式链）；伪造评测回执 409"
                    ),
                    "evidence": [
                        "api/12-approve-without-eval.json",
                        "api/13-approve-self.json",
                        "api/15-approve-reuse-after-listed.json",
                        "api/16-resolve-capability-denied.json",
                        "api/02-upload-duplicate.json",
                        "api/30-sandbox-after-revoke.json",
                        "api/10-eval-receipt-mismatch.json",
                    ],
                },
                "9_同源对账": {
                    "verdict": "PASS_API_LEVEL",
                    "facts": (
                        "listed 行 / resolve lock / Runtime 冻结 skills_lock / Run context.assembled / Run 内 load_skill /"
                        " 权威行 / 终态视图的 manifest_sha256 完全一致；"
                        "事件序列 submitted→scanned→evaluated→approved→listed→revoked 完整留痕"
                    ),
                    "evidence": ["api/34-cross-source-binding.json", "api/31-gateway-authority-rows.json"],
                },
            },
            "state_machine": {
                "events": event_seq,
                "note": "同一 name@version 的完整事件序列；沙箱运行不产生任何 cg_skill_event（F3-SKL-02 口径）",
            },
            "db": {
                "gateway_head": sqlite_rows(work / "gateway.sqlite", "select version_num from cg_alembic_version")[0][0],
                "runtime_head": sqlite_rows(work / "runtime.sqlite", "select version_num from alembic_version")[0][0],
                "gateway_tables": [
                    r[0]
                    for r in sqlite_rows(
                        work / "gateway.sqlite",
                        "select name from sqlite_master where type='table' and name like 'cg_%' order by name",
                    )
                ],
            },
            "policy_calls": policy_log,
            "not_covered": [
                (
                    "真实模型 / Console 评测回放：本 E2E 的评测回执由本地合成链路按包内 10 条用例逐条生成，"
                    "网关复核真实；未接真实 LLM 或 console-api.skill_eval 的 runtime ask 回放（本机模型与单推理 lane 归父）"
                ),
                "运行行为差异基于 MockHarness（无模型）与渐进披露 load_skill，不含真实 LLM 生成文本对比",
                "页面级 PASS_PRODUCT（浏览器操作取证）未做，本证据最高档为 PASS_API_LEVEL",
                ("沙箱为本地合成子进程隔离（禁网 shim + 超时强杀），非 docker / 生产沙箱镜像；F3-SKL-01 边界证据在本目录外已判"),
            ],
            "boundary": ("仅本地合成；真实 HTTP 仅回环（127.0.0.1）；不接真实业务 / 付费模型 / 生产 / 通知；未提交推送。"),
            "product_code_changed": "无（本 lane 只新增 scripts/verify_skill_fullchain_e2e.py 与本目录证据）",
        }
        (args.out / "live.json").write_text(json.dumps(live, ensure_ascii=False, indent=1) + "\n")
        print(
            json.dumps(
                {
                    "status": "PASS",
                    "object": f"{SKILL_NAME}@{SKILL_VERSION}",
                    "manifest_sha256": manifest_sha,
                    "events": event_seq,
                    "steps": {k: v["verdict"] for k, v in live["steps"].items()},
                    "out": str(args.out),
                },
                ensure_ascii=False,
            )
        )
        return 0
    except Exception as exc:  # noqa: BLE001 —— 顶层排障：打印日志尾部与临时目录
        print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        for label, path in (("gateway", gw_log), ("runtime", rt_log)):
            if path.exists():
                print(f"--- {label} log tail ---", file=sys.stderr)
                print("\n".join(path.read_text(errors="replace").splitlines()[-40:]), file=sys.stderr)
        print(f"workdir kept: {work}", file=sys.stderr)
        return 1
    finally:
        rec.client.close()
        for proc in (rt, gw):
            if proc is None:
                continue
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        policy.shutdown()
        connector.shutdown()
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
