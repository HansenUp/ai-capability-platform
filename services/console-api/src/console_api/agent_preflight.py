"""草稿调试准备与批量只读预检；不发布、不调用模型，也不伪称可执行未发布草稿。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from starlette.responses import JSONResponse

from console_api import eval_gate
from console_api.auth import Operator, Role, assert_assigned, require
from console_api.db import AgentVersion, SessionLocal


class PreflightRoute(APIRoute):
    """所有读取结果，包括授权和参数错误，都禁止缓存。"""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                response = await original(request)
            except HTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid preflight request"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "X-Console-User, X-Console-Tenant, X-Console-Role"
            return response

        return handle


router = APIRouter(tags=["Agent read-only preflight"], route_class=PreflightRoute)


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    expected_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class BatchPreflight(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    items: list[Target] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique_targets(self) -> BatchPreflight:
        if len({(item.agent_id, item.version) for item in self.items}) != len(self.items):
            raise ValueError("duplicate preflight targets")
        return self


async def _read(op: Operator, agent_id: str, version: str) -> dict[str, Any] | None:
    async with SessionLocal() as session:
        try:
            await assert_assigned(session, op, agent_id)
        except HTTPException as exc:
            if exc.status_code == 403:
                return None
            raise
        row = await session.scalar(
            select(AgentVersion).where(
                AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == agent_id, AgentVersion.version == version
            )
        )
        if row is None:
            return None
        # 只在当前调用内保留原始快照；响应不会返回提示词或完整config。
        return {
            "agent_id": row.agent_id,
            "version": row.version,
            "status": row.status,
            "system_prompt": row.system_prompt,
            "model_alias": row.model_alias,
            "harness": row.harness,
            "config": row.config,
            "eval_run_ref": row.eval_run_ref,
            "canary": {"percent": row.canary_percent, "allowlist": row.canary_allowlist},
        }


def _readiness(snapshot: dict[str, Any]) -> dict[str, Any]:
    issues: list[dict[str, str]] = []

    def issue(code: str, message: str, severity: Literal["error", "warning"] = "error") -> None:
        issues.append({"code": code, "severity": severity, "message": message})

    digest = None
    try:
        configuration = {key: snapshot[key] for key in ("system_prompt", "model_alias", "harness", "config")}
        encoded = json.dumps(configuration, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        digest = hashlib.sha256(encoded).hexdigest()
    except (ValueError, TypeError):
        issue("noncanonical_snapshot", "配置快照无法规范化，须先修正配置。")
    config = snapshot["config"]
    if not isinstance(config, dict):
        issue("invalid_config", "config 必须是对象。")
        config = {}
    from ai_contract.execution_constraints import validate_config

    try:
        validate_config(config)
    except ValueError as exc:
        issue("execution_constraints_invalid", str(exc))
    model = snapshot["model_alias"]
    if not isinstance(model, str) or not model.strip():
        issue("model_alias_missing", "模型别名缺失。")
    harness = snapshot["harness"]
    if harness is None or harness == "":
        issue("harness_inherited", "Harness 沿用节点默认，未核验运行节点可用性。", "warning")
    elif not isinstance(harness, str):
        issue("invalid_harness", "Harness 必须是字符串或空值。")
    if not snapshot["system_prompt"].strip():
        issue("system_prompt_empty", "系统提示词为空，请核对是否符合预期。", "warning")
    tools_declared = "tools" in config
    tools = config.get("tools", ["echo"])
    if not isinstance(tools, list) or any(not isinstance(tool, str) or not tool.strip() for tool in tools):
        issue("invalid_tools", "工具清单必须是非空工具名的数组。")
        tools = None
    limit = config.get("core_tool_limit", 20)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        issue("invalid_core_tool_limit", "核心工具上限必须是非负整数，预检不会自动改写。")
        limit = None
    if isinstance(limit, int) and isinstance(tools, list) and len(tools) > limit:
        issue("tools_truncated_by_limit", "工具引用数超过当前预装上限，Runtime 可能截断；请核对。", "warning")
    skills = config.get("skills", [])
    if not isinstance(skills, list) or any(
        not isinstance(skill, dict)
        or not isinstance(skill.get("name"), str)
        or not skill["name"].strip()
        or not isinstance(skill.get("version"), str)
        or not skill["version"].strip()
        for skill in skills
    ):
        issue("invalid_skills", "Skill 引用需明确名称和字符串版本；未验证签名、授权或上架状态。")
        skills = None
    redlines = config.get("redlines", {})
    if not isinstance(redlines, dict):
        issue("invalid_redlines", "红线配置必须是对象。")
    elif "deny_tools" in redlines and (
        not isinstance(redlines["deny_tools"], list)
        or any(not isinstance(name, str) or not name.strip() for name in redlines["deny_tools"])
    ):
        issue("invalid_redline_tools", "红线禁止工具必须是工具名数组。")
    status = snapshot["status"]
    if status not in {"draft", "published", "retired"}:
        issue("invalid_version_status", "版本状态不在已知生命周期内。")
    actions = ["edit_draft", "inspect_release_gate"] if status == "draft" else ["copy_new_draft", "inspect_release_gate"]
    if status == "published":
        actions.append("open_existing_run_debug")
    return {
        "agent_id": snapshot["agent_id"],
        "version": snapshot["version"],
        "status": status,
        "config_digest": digest,
        "validation_scope": "local_structural_subset",
        "runtime_validation": "not_checked",
        "configuration_valid": not any(item["severity"] == "error" for item in issues),
        "issues": issues,
        "summary": {
            "model_alias": model,
            "harness": harness,
            "tools_declared": tools_declared,
            "configured_tool_names": tools,
            "core_tool_limit": limit,
            "skill_references": [{"name": skill["name"], "version": skill["version"]} for skill in skills] if skills is not None else None,
            "capability_authorization": "not_checked",
            "model_connectivity": "not_checked",
            "skill_verification": "not_checked",
        },
        "evaluation": {"status": "not_checked", "policy": eval_gate.policy_snapshot(snapshot["agent_id"])},
        "draft_execution_supported": False,
        "next_actions": actions,
        "checked_at": datetime.now(UTC).isoformat(),
        "snapshot_guaranteed": False,
        "mutations": False,
    }


@router.get("/agents/{agent_id}/versions/{version}/debug-readiness")
async def debug_readiness(
    agent_id: Annotated[str, Path(min_length=1, max_length=64)],
    version: Annotated[str, Path(min_length=1, max_length=32)],
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    """检查当前可见快照，不执行、不将配置有效推断为授权或评测通过。"""
    snapshot = await _read(op, agent_id, version)
    if snapshot is None:
        raise HTTPException(404, "Agent version unavailable")
    return _readiness(snapshot)


@router.post("/agents/preflight")
async def batch_preflight(body: BatchPreflight, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    """有界只读计算；逐项授权，不发布、不变更状态、不调用外部来源。"""
    items: list[dict[str, Any]] = []
    for target in body.items:
        base: dict[str, Any] = {"agent_id": target.agent_id, "version": target.version}
        snapshot = await _read(op, target.agent_id, target.version)
        if snapshot is None:
            items.append(base | {"status": "unavailable"})
            continue
        result = _readiness(snapshot)
        if target.expected_digest is not None and result["config_digest"] != target.expected_digest:
            items.append(base | {"status": "changed"})
            continue
        items.append(base | {"status": "checked", "readiness": result})
    return {"items": items, "mutations": False, "snapshot_guaranteed": False}
