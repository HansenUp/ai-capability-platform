#!/usr/bin/env python3
"""为本地合成环境造"默认数据"：知识库 + 示例 Agent（+ 直连网关的 MCP/Skill）。

背景：fixture 内置出站围栏只放行 idp.test 与模型源，Console→自建网关的转发在夹具内被拦，
故 MCP/Skill 走**网关直连**造数（数据真实持久化，页面转发可见性另记）；知识库走 Runtime、
Agent 走 Console（这两条链路页面可见）。

用法：.venv/bin/python scripts/seed_demo_capabilities.py --env /tmp/.../env8.json [--gateway URL --gateway-admin TOKEN]
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any

import httpx


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", type=Path, required=True, help='{"web","runtime","console","tokens"}')
    ap.add_argument("--gateway", default="http://127.0.0.1:8082")
    ap.add_argument("--gateway-admin", default="kbq-seed-admin-token")
    args = ap.parse_args()
    env = json.loads(args.env.read_text())
    toks = json.loads(Path(env["tokens"]).read_text())
    alice, bob = toks["alice"], toks.get("bob")
    rt, con, gw = env["runtime"].rstrip("/"), env["console"].rstrip("/"), args.gateway.rstrip("/")
    human = {"Authorization": f"Bearer {alice}", "X-AI-Subject": "human:alice", "X-AI-Tenant": "default"}
    console_h = {"Authorization": f"Bearer {alice}", "X-Console-User": "alice", "X-Console-Role": "TENANT_ADMIN",
                 "X-Console-Tenant": "default", "X-AI-User-Token": alice}
    admin = {"X-Gateway-Admin-Token": args.gateway_admin}
    out: dict[str, Any] = {"steps": {}}
    c = httpx.Client(timeout=90)

    # ---------- 1) MCP：注册 ticket server（真实探活）+ 登记能力 ----------
    reg = c.post(gw + "/mcp/servers", headers=admin,
                 json={"name": "ticket-mcp", "endpoint": "http://127.0.0.1:8091", "protocol": "rest",
                       "auth_type": "inherit", "system": "ticket", "version": "1"})
    out["steps"]["mcp_register"] = {"status": reg.status_code,
                                    "body": reg.json() if reg.content else None}
    tools = c.get(gw + "/mcp/servers/ticket-mcp", headers={**admin, **human})
    manifest = [t["name"] for t in (tools.json()[0].get("tools") or [])] if tools.status_code == 200 else []
    out["steps"]["mcp_manifest"] = manifest
    registered = []
    for name, risk, dry, idem in (("ticket.search", "read", False, False),
                                  ("ticket.get", "read", False, False),
                                  ("ticket.close_batch", "write_high", True, True)):
        if name not in manifest:
            continue
        body = {"id": "cap." + name, "name": name, "description": f"工单 MCP 工具 {name}（本地合成）",
                "type": "mcp_tool", "risk_level": risk, "data_class": "public", "connector": "ticket-mcp",
                "supports_dry_run": dry, "requires_idempotency_key": idem}
        if idem:
            body["compensate_tool"] = "ticket.reopen_batch"
        r = c.post(gw + "/capabilities", headers=admin, json=body)
        registered.append({"name": name, "status": r.status_code})
    out["steps"]["capabilities"] = registered

    # 1b) 授权绑定：能力条目只有绑到 Agent 才进第一级发现投影（binding(core) ∩ published ∩ 租户）。
    #     只读工具绑 core；写工具绑 discoverable（第二轮发现，不默认进上下文）。
    bindings = []
    for agent_id in ("demo-support-assistant", "demo-knowledge-qa"):
        for name, kind in (("ticket.search", "core"), ("ticket.get", "core"), ("ticket.close_batch", "discoverable")):
            cid = "cap." + name
            r = c.put(f"{con}/agents/{agent_id}/capability-bindings/{cid}", headers=console_h, params={"kind": kind},
                      json={"agent_id": agent_id, "capability_id": cid, "kind": kind})
            bindings.append({"agent": agent_id, "capability": name, "kind": kind, "status": r.status_code})
    out["steps"]["bindings"] = bindings

    # ---------- 2) 知识库：建 KB + 2 文档 + 真实 MiniLM 索引 ----------
    KB_NAME = "售后政策知识库（示例）"
    existing = c.get(rt + "/v1/rag/kb/kbs", headers=human)
    rows = (existing.json() or {})
    rows = rows.get("items") if isinstance(rows, dict) else rows
    kb = next((row for row in (rows or []) if isinstance(row, dict) and row.get("name") == KB_NAME), None)
    if kb is None:
        kb = c.post(rt + "/v1/rag/kb/kbs", headers=human,
                    json={"request_id": str(uuid.uuid4()), "name": KB_NAME,
                          "chunking": {"strategy": "char-fixed", "size": 256, "overlap": 32}}).json()
    kb_id = kb["kb_id"]
    have_docs = {row["filename"] for row in (c.get(f"{rt}/v1/rag/kb/kbs/{kb_id}/documents", headers=human).json() or {}).get("items", [])}
    docs = {
        "退货与退款政策.md": "合成示例：客户可在签收后 7 天内申请无理由退货，商品需保持完好并附赠品。\n\n"
                            "合成示例：退款在质检通过后 3 个工作日内原路退回；质量问题由平台承担运费。\n\n"
                            "合成示例：生鲜类商品不支持无理由退货，但质量问题可全额退款。",
        "保修与维修说明.md": "合成示例：GW200 主机保修三年，GW300 保修一年，均自签收日起算。\n\n"
                            "合成示例：保修期内非人为损坏免费更换；人为损坏按成本收费，需提供购买凭证。\n\n"
                            "合成示例：延保服务需在购机后 90 天内购买，最长可延至五年。",
    }
    for name, content in docs.items():
        if name in have_docs:
            continue
        r = c.post(f"{rt}/v1/rag/kb/kbs/{kb_id}/documents", headers=human,
                   json={"request_id": str(uuid.uuid4()), "filename": name, "content": content, "synthetic": True})
        assert r.status_code == 201, r.text
    detail = c.get(f"{rt}/v1/rag/kb/kbs/{kb_id}", headers=human).json()
    # 幂等：已有 active 索引版本就复用。重复造数若重建索引，会把旧版本置 retired，
    # 已发布 Agent 里冻结的引用随即失效（KB_VERSION_RETIRED），示例 Agent 就无法真正 Run。
    versions = c.get(f"{rt}/v1/rag/kb/kbs/{kb_id}/index-versions", headers=human).json() or {}
    active = [v for v in (versions.get("items") or []) if v.get("status") == "active"]
    if active:
        ver = max(active, key=lambda v: int(v.get("version") or 0))
        build_status = "reused-active"
    else:
        models = c.get(rt + "/v1/rag/kb/embedding-models", headers=human)
        pinned = next((m for m in (models.json() or {}).get("items", []) if m.get("id") == "local-pretrained-minilm384"), None)
        neural_models = (pinned or {}).get("models")
        build = c.post(f"{rt}/v1/rag/kb/kbs/{kb_id}/index-versions", headers=human,
                       json={"request_id": str(uuid.uuid4()), "expected_kb_revision": detail["revision"],
                             "confirm": True, "chunking": {"strategy": "char-fixed", "size": 256, "overlap": 32},
                             "embedding_source": "local-pretrained-minilm384",
                             **({"neural_models": neural_models} if neural_models else {})})
        ver = build.json() if build.content else {}
        build_status = build.status_code
        out["steps"]["kb_build"] = {"status": build.status_code, "version": ver.get("version"),
                                    "embedding": ver.get("embedding")}
        # 建索引失败时退回合成的特征哈希（如实记录），保证示例可用
        if build.status_code != 201:
            detail = c.get(f"{rt}/v1/rag/kb/kbs/{kb_id}", headers=human).json()
            build = c.post(f"{rt}/v1/rag/kb/kbs/{kb_id}/index-versions", headers=human,
                           json={"request_id": str(uuid.uuid4()), "expected_kb_revision": detail["revision"],
                                 "confirm": True, "chunking": {"strategy": "char-fixed", "size": 256, "overlap": 32}})
            ver = build.json() if build.content else {}
            out["steps"]["kb_build"] = {"status": build.status_code, "version": ver.get("version"),
                                        "embedding": ver.get("embedding"), "fallback": True}
    out["steps"]["kb"] = {"kb_id": kb_id, "name": kb["name"], "documents": len(docs),
                          "build_status": build_status, "version": ver.get("version"),
                          "embedding": ver.get("embedding"), "index_digest": ver.get("index_digest"),
                          "chunk_count": ver.get("chunk_count")}

    # ---------- 3) Skill：直连网关上传（+ 沙箱观测） ----------
    skill_out: dict[str, Any] = {}
    try:
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/capability-gateway/tests"))
        from skill_testkit import files as skill_files, tgz

        pkg = skill_files("ticket-summarizer", caps="cap.ticket.search cap.ticket.get")
        pkg["scripts/summarize.py"] = (
            b"import json,sys\n"
            b"q=sys.stdin.read().strip()\n"
            b"print(json.dumps({'summary':'\\u5de5\\u5355\\u6458\\u8981\\uff1a'+q,'fields':['id','status','owner']},"
            b"ensure_ascii=False))\n"
        )
        pkg["SKILL.md"] = pkg["SKILL.md"].replace(b"ai-platform.sandbox: none", b"ai-platform.sandbox: read-only")
        up = c.post(gw + "/skills", headers={**admin, "X-AI-User-Token": alice, "X-AI-Subject": "human:alice",
                                            "X-AI-Tenant": "default"},
                    files={"package": ("ticket-summarizer.tgz", tgz(pkg), "application/gzip")})
        skill_out["upload"] = {"status": up.status_code, "body": up.json() if up.content else None}
        sb = c.post(gw + "/skills/ticket-summarizer/versions/1.0.0/sandbox-run",
                    headers={**admin, "X-Operator": "alice"}, json={"sample_input": "T-1001 待处理"})
        skill_out["sandbox"] = {"status": sb.status_code,
                                "mode": (sb.json() or {}).get("mode") if sb.content else None,
                                "stdout": ((sb.json() or {}).get("output") or {}).get("stdout") if sb.content else None}
    except Exception as exc:  # noqa: BLE001 —— 造数脚本，失败如实记录
        skill_out["error"] = f"{type(exc).__name__}: {exc}"
    out["steps"]["skill"] = skill_out

    # ---------- 4) 示例 Agent（挂知识库 + 本地工具）并发布 ----------
    kb_contract = c.get(f"{rt}/v1/rag/kb/kbs/{kb_id}/mount-contract", headers=human)
    digest = (kb_contract.json() or {}).get("version_fingerprint") if kb_contract.status_code == 200 else None
    kb_ref = {"kb_id": kb_id, "version": int(ver.get("version") or 1),
              "index_digest": digest or ver.get("index_digest")}
    agents = [
        {"agent_id": "demo-support-assistant",
         "system_prompt": "你是售后客服助手。回答客户问题时先检索知识库，引用政策原文并给出处理步骤；不确定时明确说明并转人工。",
         "config": {"tools": ["echo"], "skills": [], "synthetic_rag_kb": {**kb_ref, "top_k": 3}}},
        {"agent_id": "demo-knowledge-qa",
         "system_prompt": "你是企业内部知识问答助手。只依据知识库内容作答，逐条标注来源文件名与段落。",
         "config": {"tools": ["echo"], "skills": [], "synthetic_rag_kb": {**kb_ref, "top_k": 5}}},
    ]
    existing = {row["agent_id"]: row for row in (c.get(con + "/agents", headers=console_h).json() or [])}
    made = []
    for a in agents:
        # 已发布版本不可变（产品语义）：引用变了就新建下一个版本，而不是改旧版。
        # 新版本行不存在时 expected_revision 必须为 0；已存在的草稿要按当前 revision。
        rows = [r for r in (c.get(con + "/agents", headers=console_h).json() or []) if r.get("agent_id") == a["agent_id"]]
        by_version = {str(r.get("version")): r for r in rows if isinstance(r, dict)}
        pinned = next((v for v, r in by_version.items()
                       if r.get("status") == "published"
                       and ((r.get("config") or {}).get("synthetic_rag_kb") or {}).get("kb_id") == kb_id
                       and int(((r.get("config") or {}).get("synthetic_rag_kb") or {}).get("version") or 0) == kb_ref["version"]
                       and ((r.get("config") or {}).get("synthetic_rag_kb") or {}).get("index_digest") == kb_ref["index_digest"]), None)
        if pinned:
            made.append({"agent_id": a["agent_id"], "version": pinned, "create": "already-pinned"})
            continue
        draft = next((v for v, r in by_version.items() if r.get("status") == "draft"), None)
        if draft:
            target, expected = draft, int(by_version[draft].get("revision") or 1)
        else:
            numbers = [int(v) for v in by_version if v.isdigit()] or [0]
            target, expected = str(max(numbers) + 1), 0
        r = c.post(con + "/agents", headers=console_h,
                   json={**a, "version": target, "expected_revision": expected})
        entry = {"agent_id": a["agent_id"], "version": target, "create": r.status_code}
        if r.status_code in (200, 201):
            # 0% 预发布：产品既有语义（canary_percent=0 + 白名单为预发布，不经正式质量闸门）。
            # 白名单主体用 Runtime 的 principal.subject 形式（用户令牌 → human:<sub>），否则该版本对本人不可见。
            p = c.post(f"{con}/agents/{a['agent_id']}/versions/{target}/publish",
                       headers=console_h, json={"canary_percent": 0, "canary_allowlist": ["human:alice"]})
            entry["publish"] = p.status_code
            entry["publish_body"] = p.text[:200]
        else:
            entry["error"] = r.text[:200]
        made.append(entry)
    out["steps"]["agents"] = made

    print(json.dumps(out, ensure_ascii=False, indent=1))
    Path("/tmp/kbq-page/seed-result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
