"""Strict current tool observation, never an execution/quality authorization.

The supplied target is a declaration from Console, not proof that Runtime owns a
persisted version. Console must bind it to its currently assigned saved target.
Legacy assembly/default/fallback and draft-save semantics are unchanged.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from dataclasses import replace

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from ai_contract import ToolSpec
from ai_contract.execution_constraints import validate_config
from runtime import gateway_client
from runtime.api import auth, workbench
from runtime.api.auth import Principal

PROTOCOL = "builder-tool-compatibility-v1"
PROFILE = "bounded-local-text-v1"
# 既有首版准入工具集（C批C2后仅作 fail-closed 回退基线，不再是唯一准入面：
# admitted scope 每次调用经 derive_admitted_tools 从网关目录 fresh 派生）。
READ_TOOLS = frozenset({"ticket.get", "ticket.search"})
CATALOG_ADMITTED_SOURCE = "gateway_catalog"
LEGACY_ADMITTED_SOURCE = "legacy_whitelist_fallback"
_FIELDS = {"system_prompt", "model_alias", "harness", "config"}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def validate_snapshot(snapshot):
    if (
        type(snapshot) is not dict
        or set(snapshot) - {"agent_id", "version", "payload", "profile", "expected_catalog_digest"}
        or not {"agent_id", "version", "payload", "profile"} <= set(snapshot)
        or snapshot.get("profile") != PROFILE
    ):
        raise HTTPException(422, "tool compatibility snapshot invalid")
    for key, limit in (("agent_id", 64), ("version", 32)):
        value = snapshot[key]
        if type(value) is not str or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
            raise HTTPException(422, "tool compatibility target invalid")
    expected = snapshot.get("expected_catalog_digest")
    if "expected_catalog_digest" in snapshot and (type(expected) is not str or re.fullmatch(r"[a-f0-9]{64}", expected) is None):
        raise HTTPException(422, "expected schema digest invalid")
    payload = snapshot["payload"]
    if (
        type(payload) is not dict
        or set(payload) != _FIELDS
        or type(payload["config"]) is not dict
        or type(payload["system_prompt"]) is not str
        or type(payload["model_alias"]) is not str
        or not 1 <= len(payload["model_alias"]) <= 64
        or payload["harness"] is not None
        and (type(payload["harness"]) is not str or len(payload["harness"]) > 32)
    ):
        raise HTTPException(422, "complete draft payload invalid")
    try:
        digest(payload)
        validate_config(payload["config"])
    except (ValueError, TypeError):
        raise HTTPException(422, "draft configuration invalid") from None
    config = payload["config"]
    names = config.get("tools", ["echo"])
    if (
        type(names) is not list
        or len(names) > 8
        or any(type(n) is not str or re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", n) is None for n in names)
        or len(set(names)) != len(names)
    ):
        raise HTTPException(422, "tool declaration invalid")
    return deepcopy(payload), list(names), "inherit" if "tools" not in config else "selected" if names else "none"


async def _fresh(principal):
    workbench.user_scope(principal)
    if not auth.settings.auth_required or not principal.subject.startswith("human:"):
        raise HTTPException(403, "signed human required for tool compatibility")
    claims = await auth.verify_jwt(principal.token)
    current = replace(auth.principal_from_claims(claims), token=principal.token)
    workbench.user_scope(current)
    if current != principal:
        raise HTTPException(403, "tool compatibility identity changed")
    return current


async def _request(method, path, principal, **kwargs):
    try:
        response = await gateway_client.request(method, path, user_token=principal.token, timeout_s=3, **kwargs)
    except httpx.HTTPError:
        raise HTTPException(502, "current tool policy source unavailable") from None
    if response.status_code in {401, 403}:
        raise HTTPException(response.status_code, "current tool authorization rejected")
    if response.status_code == 404:
        raise HTTPException(403, "current tool unavailable or unauthorized")
    if response.status_code != 200 or len(response.content) > 131072:
        raise HTTPException(502, "current tool policy source unavailable")
    try:
        value = response.json()
    except ValueError:
        raise HTTPException(502, "current tool policy response invalid") from None
    if type(value) is not dict:
        raise HTTPException(502, "current tool policy response invalid")
    return value


async def derive_admitted_tools(snapshot, names, principal):
    """Admitted scope, derived fresh from the authoritative gateway catalog (C-CAP C2).

    Same channel as ``_catalog`` (``GET /capabilities?subject=&agent=&names=``，即
    binding(core) ∩ names ∩ published ∩ 租户 的权威目录读) but tolerant of partially
    missing names: presence determines the admitted set instead of raising. The
    strict catalog/decision double read in ``inspect``/``admit`` stays unchanged
    and remains the verification authority; this derivation only decides scope.

    Fail-closed fallback: any transport/auth/shape failure returns the legacy
    first-version whitelist (``READ_TOOLS``) with
    ``LEGACY_ADMITTED_SOURCE``——不可达时不放开未知工具，只保留既有面；调用方
    须把来源标注进回执。Declared names present in the catalog but not
    read-only stay outside the admitted scope (bounded local read-only profile
    unchanged)。
    """
    try:
        body = await _request(
            "GET",
            "/capabilities",
            principal,
            params={"subject": principal.subject, "agent": snapshot["agent_id"], "names": ",".join(names)},
        )
    except HTTPException:
        return set(READ_TOOLS), LEGACY_ADMITTED_SOURCE
    tools = body.get("tools")
    if body.get("subject") != principal.subject or body.get("agent") != snapshot["agent_id"] or type(tools) is not list:
        return set(READ_TOOLS), LEGACY_ADMITTED_SOURCE
    found: set[str] = set()
    for raw in tools:
        if type(raw) is not dict or raw.get("tenant") != principal.tenant_id or raw.get("name") not in names or raw["name"] in found:
            return set(READ_TOOLS), LEGACY_ADMITTED_SOURCE
        if raw.get("risk_level") != "read":
            continue  # 目录内但非只读：仍在 bounded local read-only scope 之外
        found.add(raw["name"])
    return found, CATALOG_ADMITTED_SOURCE


async def _catalog(snapshot, names, principal):
    body = await _request(
        "GET", "/capabilities", principal, params={"subject": principal.subject, "agent": snapshot["agent_id"], "names": ",".join(names)}
    )
    tools = body.get("tools")
    if body.get("subject") != principal.subject or body.get("agent") != snapshot["agent_id"] or type(tools) is not list:
        raise HTTPException(502, "current tool catalog binding invalid")
    found = {}
    for raw in tools:
        if type(raw) is not dict or raw.get("tenant") != principal.tenant_id or raw.get("name") not in names or raw["name"] in found:
            raise HTTPException(502, "current tool catalog scope invalid")
        try:
            spec = ToolSpec.model_validate({k: v for k, v in raw.items() if k in ToolSpec.model_fields}).model_dump(mode="json")
        except ValidationError:
            raise HTTPException(502, "current tool descriptor invalid") from None
        if not spec.get("capability_id") or spec["risk_level"] != "read":
            raise HTTPException(403, "only current read-only registered tools are observable")
        found[spec["name"]] = {"spec": spec, "tenant": raw["tenant"], "system": raw.get("system")}
    if set(found) != set(names):
        raise HTTPException(403, "current tool unavailable or unauthorized")
    return [found[name] for name in names]


async def _decisions(snapshot, catalog, principal):
    rows = []
    for entry in catalog:
        spec = entry["spec"]
        value = await _request(
            "POST",
            "/authz/check",
            principal,
            json={
                "agent": snapshot["agent_id"],
                "agent_version": snapshot["version"],
                "agent_tenant": principal.tenant_id,
                "capability": spec["capability_id"],
                "approved": False,
                "taint": [],
            },
        )
        if value.get("reason") == "policy_unavailable" or value.get("decision") not in {"allow", "deny", "require_approval"}:
            raise HTTPException(502, "current tool authorization unavailable")
        if value["decision"] != "allow":
            raise HTTPException(403, "current tool authorization denied or requires separate approval")
        rows.append({"name": spec["name"], "schema_digest": digest(entry), "decision": "allow"})
    return rows


async def inspect(snapshot: dict, principal: Principal) -> dict:
    payload, names, mode = validate_snapshot(snapshot)
    current = await _fresh(principal)
    catalog, authorized = [], []
    status = "not_applicable" if mode == "none" else "not_checked"
    if mode == "selected":
        # C批C2：admitted scope 从网关目录 fresh 派生（不可达 fail-closed 回退既有白名单），
        # 不再用静态 READ_TOOLS 判定；随后的 catalog/decision 双读校验保持不变。
        admitted, _source = await derive_admitted_tools(snapshot, names, current)
        outside = sorted(set(names) - admitted)
        if outside:
            raise HTTPException(403, "selected tools outside bounded local read-only scope: " + ",".join(outside))
    if mode == "selected":
        catalog = await _catalog(snapshot, names, current)
        authorized = await _decisions(snapshot, catalog, current)
        after = await _catalog(snapshot, names, current)
        again = await _decisions(snapshot, after, current)
        if digest(catalog) != digest(after) or digest(authorized) != digest(again):
            raise HTTPException(409, "tool schema changed; read current compatibility again")
        status = "verified_current_read"
    await _fresh(principal)
    bound = {
        "tenant_id": current.tenant_id,
        "subject": current.subject,
        "agent_id": snapshot["agent_id"],
        "version": snapshot["version"],
        "config_digest": digest(payload),
        "tool_mode": mode,
        "catalog": catalog,
    }
    catalog_digest = digest(bound)
    if snapshot.get("expected_catalog_digest", catalog_digest) != catalog_digest:
        raise HTTPException(409, "tool schema observation is stale; inspect current configuration again")
    cfg = payload["config"]
    support, reasons = "supported_configuration", []
    if any(key in cfg for key in ("synthetic_rag", "rag", "retrieval", "retrieval_config", "knowledge")):
        support, reasons = "not_checked", ["RAG_EXECUTION_PROFILE_NOT_EVALUATED"]
    elif cfg.get("data_class", "public") != "public":
        support, reasons = "unsupported", ["LOCAL_TEXT_REQUIRES_PUBLIC_INPUT"]
    elif mode != "none":
        support, reasons = "unsupported", ["LOCAL_TEXT_REQUIRES_EXPLICIT_NO_TOOLS"]
    elif any(
        cfg.get(key)
        for key in ("skills", "hooks", "resource_mounts", "discovery", "summaries", "user_input", "draft_tools", "quality_tools")
    ):
        support, reasons = "unsupported", ["LOCAL_TEXT_AUXILIARY_CONFIGURATION_UNSUPPORTED"]
    return {
        "protocol": PROTOCOL,
        "profile": PROFILE,
        "agent_id": snapshot["agent_id"],
        "version": snapshot["version"],
        "tenant_id": current.tenant_id,
        "subject": current.subject,
        "config_digest": digest(payload),
        "tool_mode": mode,
        "effective_tools": names,
        "configuration_support": {"status": support, "reason_codes": reasons},
        "current_authorization": {"status": status, "tools": authorized},
        "catalog_digest": catalog_digest,
        "authorizes_actions": False,
        "quality_eligible": False,
        "executes_actions": False,
        "snapshot_guaranteed": False,
    }
