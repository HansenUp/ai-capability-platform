"""Skill 沙箱试跑（F3-SKL-01/02）：上传后、提交审核前，在隔离进程里跑包内声明的样例。

判据要点：
- **真实隔离执行**：包内 ``scripts/*.py`` 入口在子进程中运行（独立临时目录、最小环境、无网络、
  超时强杀），stdin 收样例 JSON、stdout 为输出；不是"看声明"冒充执行；
- **真实不可执行如实说明**：包内没有可执行脚本时 ``mode=instructional``、``executable=false``，
  只展示 SKILL.md 正文与样例摘要，不伪造输出；
- **与 S9 隔离**（B3-R3/R2）：本模块不调用 ``skill_repo.save``、不写 ``cg_skill_event``、不改
  ``SkillVersion.status``；沙箱记录是独立 append-only 审计（``cg_skill_sandbox``）；
- 每次试跑（成功/超时/异常/不可执行）都留审计，含耗时、退出码、脱敏预览与输出摘要。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from capability_gateway import state
from capability_gateway.auth import require_admin_or_service, require_gateway_admin
from capability_gateway.catalog import SkillSandboxRecord
from capability_gateway.errors import GatewayError, responses
from capability_gateway.scan import parse_package
from capability_gateway.skill_sign import read_tgz, sha256_hex

router = APIRouter()
SANDBOX_TIMEOUT_S = 10
MAX_OUTPUT_BYTES = 8 * 1024
# 只允许"未进入审核后阶段"的版本做沙箱；listed/deprecated/revoked 走正式链
SANDBOX_STATUSES = frozenset({"submitted", "scanned", "scan_failed", "eval_failed"})
RUNNER = '''import socket, sys
def _deny(*a, **k):
    raise OSError("network access is disabled in skill sandbox")
socket.socket = _deny
socket.create_connection = _deny
socket.getaddrinfo = _deny
path = sys.argv[1]
src = open(path, encoding="utf-8").read()
g = {"__name__": "__main__", "__file__": path}
exec(compile(src, path, "exec"), g)
'''


class SandboxRunIn(BaseModel):
    sample_input: str | None = Field(default=None, max_length=8000)
    entrypoint: str | None = Field(default=None, max_length=256)  # 包内相对路径，如 scripts/main.py


class SandboxRunOut(BaseModel):
    audit_id: str
    name: str
    version: str
    mode: str  # code | instructional
    executable: bool
    output: dict[str, Any]
    exit_code: int | None = None
    timed_out: bool = False
    duration_ms: float
    sandbox_level: str = "process-isolated"
    network_isolated: bool = True
    s9_state_touched: bool = False  # 恒 false：沙箱与评测状态机分离
    skill_md_excerpt: str | None = None
    sample_cases: list[dict[str, Any]] = Field(default_factory=list)


def _digest(value: Any) -> str:
    canon = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _redact(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:20]:
            if any(m in str(k).lower() for m in ("phone", "mobile", "email", "id_card", "token", "secret", "password")):
                out[str(k)] = "***"
            else:
                out[str(k)] = _redact(v, depth=depth + 1)
        return out
    if isinstance(value, list):
        return [_redact(v, depth=depth + 1) for v in value[:3]] + (["…"] if len(value) > 3 else [])
    if isinstance(value, str):
        return value[:200] + ("…" if len(value) > 200 else "")
    if isinstance(value, int | float | bool) or value is None:
        return value
    return str(value)[:200]


async def _package(rec: Any) -> Any:
    """读取并校验源包（与 skills._source 同一收敛路径：digest 不符即 502，不静默）。"""
    data = await state.skill_store.get(rec.source_key)
    if sha256_hex(data) != rec.source_sha256:
        raise GatewayError(502, "package_corrupted", "stored source package does not match its digest")
    return parse_package(read_tgz(data))


def _pick_entry(scripts: list[str], requested: str | None) -> str:
    if requested:
        if requested not in scripts:
            raise GatewayError(404, "unknown_entrypoint", f"entrypoint '{requested}' is not a packaged script")
        return requested
    if len(scripts) == 1:
        return scripts[0]
    raise GatewayError(409, "entrypoint_required", "package has multiple scripts; specify entrypoint")


def _run_entry(pkg: Any, entry: str, sample: str | None) -> tuple[dict[str, Any], int | None, bool, float]:
    """在隔离子进程执行包内入口：独立临时目录 + 最小环境 + 禁网 shim + 超时强杀。"""
    tmp = Path(tempfile.mkdtemp(prefix="skill-sandbox-"))
    try:
        for rel, data in pkg.files.items():
            target = tmp / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        runner = tmp / "_sandbox_runner.py"
        runner.write_text(RUNNER, encoding="utf-8")
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        started = time.monotonic()
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(runner), str(tmp / entry)],
                input=(sample or "").encode("utf-8"),
                capture_output=True,
                timeout=SANDBOX_TIMEOUT_S,
                cwd=tmp,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return ({"stdout": (exc.stdout or b"")[:MAX_OUTPUT_BYTES].decode("utf-8", "replace"),
                     "stderr": "sandbox timed out", "timed_out": True}, None, True, round((time.monotonic() - started) * 1000, 3))
        out = proc.stdout[:MAX_OUTPUT_BYTES].decode("utf-8", "replace")
        err = proc.stderr[:MAX_OUTPUT_BYTES].decode("utf-8", "replace")
        return ({"stdout": out, "stderr": err}, proc.returncode, False, round((time.monotonic() - started) * 1000, 3))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@router.post(
    "/skills/{name}/versions/{version}/sandbox-run",
    dependencies=[Depends(require_gateway_admin)],
    responses=responses(401, 403, 404, 409, 502),
)
async def sandbox_run(
    name: str,
    version: str,
    body: SandboxRunIn,
    x_operator: Annotated[str | None, Header()] = None,
) -> SandboxRunOut:
    """跑一次沙箱试跑：有 scripts/ 则真实隔离执行，无则如实不可执行；一律留审计，S9 状态机零改动。"""
    rec = await state.skills.get(name, version)
    if rec is None:
        raise GatewayError(404, "unknown_skill", "unknown skill version")
    if rec.status not in SANDBOX_STATUSES:
        raise GatewayError(409, "sandbox_unavailable", f"{name}@{version} is {rec.status}; sandbox runs are for pre-review versions")
    pkg = await _package(rec)
    scripts = sorted(p for p in pkg.files if p.startswith("scripts/") and p.endswith(".py"))
    op = (x_operator or "")[:256]
    actor = rec.submitted_by
    base = SkillSandboxRecord(
        id=uuid.uuid4().hex, name=name, version=version, tenant=rec.tenant, actor=actor, operator=op,
        sample_input_digest=_digest(body.sample_input) if body.sample_input else None, created_at=time.time(),
    )
    if not scripts:
        # 纯指令型 Skill：没有可执行代码 —— 如实说明，不伪造输出
        audit = await state.catalog.create_sandbox_run(base.model_copy(update={
            "mode": "instructional",
            "output_preview": {"executable": False, "reason": "package has no scripts/*.py"},
            "duration_ms": 0.0,
        }))
        return SandboxRunOut(
            audit_id=audit.id, name=name, version=version, mode="instructional", executable=False,
            output={"executable": False, "reason": "package has no scripts/*.py; nothing to execute"},
            duration_ms=0.0, skill_md_excerpt=pkg.body[:500],
            sample_cases=[{"id": c.get("id"), "input": _redact(c.get("input"))} for c in pkg.cases[:3]],
        )
    entry = _pick_entry(scripts, body.entrypoint)
    output, exit_code, timed_out, duration_ms = _run_entry(pkg, entry, body.sample_input)
    error_code = None
    if timed_out:
        error_code = "sandbox_timeout"
    elif exit_code:
        error_code = "sandbox_exit_nonzero"
    audit = await state.catalog.create_sandbox_run(base.model_copy(update={
        "mode": "code",
        "entrypoint": entry,
        "output_digest": _digest(output),
        "output_preview": _redact(output),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_ms": duration_ms,
        "error_code": error_code,
    }))
    return SandboxRunOut(
        audit_id=audit.id, name=name, version=version, mode="code", executable=True, output=output,
        exit_code=exit_code, timed_out=timed_out, duration_ms=duration_ms, skill_md_excerpt=pkg.body[:500],
    )


@router.get(
    "/skills/{name}/versions/{version}/sandbox-runs",
    dependencies=[Depends(require_admin_or_service)],
    responses=responses(401, 403, 404),
)
async def list_sandbox_runs(name: str, version: str, limit: int = 50) -> list[SkillSandboxRecord]:
    """某 Skill 版本的沙箱审计（最新在前；只读、append-only、与 S9 状态机分离）。"""
    if await state.skills.get(name, version) is None:
        raise GatewayError(404, "unknown_skill", "unknown skill version")
    return await state.catalog.list_sandbox_runs(name=name, version=version, limit=limit)
