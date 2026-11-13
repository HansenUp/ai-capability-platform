"""One public engineering model diagnostic through real Console and Runtime.

Not product acceptance: HTTP creates only a test session and one planning Turn.
No human confirmation, target save, target Run or quality/release is automated.
Credentials stay in the owned process/private directory and are never archived.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from local_validation_env import load_model_env

from ai_contract import builder_human_sources_v1 as sources


def main():
    from ai_contract import builder_semantic_extract_v5 as semantic

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--protocol", choices=["v5", "v6", "v7", "v8", "v9"], default="v5")
    args = parser.parse_args()
    if args.protocol == "v6":
        from ai_contract import builder_semantic_extract_v6

        semantic = builder_semantic_extract_v6
    if args.protocol == "v7":
        from ai_contract import builder_semantic_extract_v7

        semantic = builder_semantic_extract_v7
    if args.protocol == "v8":
        from ai_contract import builder_semantic_extract_v8

        semantic = builder_semantic_extract_v8
    if args.protocol == "v9":
        from ai_contract import builder_semantic_extract_v9

        semantic = builder_semantic_extract_v9
    if args.evidence.exists():
        raise ValueError("Refusing to overwrite or replay a diagnostic directory")
    args.evidence.mkdir(parents=True)
    root = Path(__file__).resolve().parents[1]
    message = '创建一个公开文本助手。人设为“只回答公开合成问题。”，模型为“local-qwen”，执行器为“mock”，配置为 {"tools":[]}。'
    if args.protocol == "v6":
        message = (
            "请建设公开合成说明助手：系统提示词是“只给出简短的合成解释。”；模型选“local-qwen”，适配器"
            '选“mock”。完整配置为 {"tools":[],"response_style":"brief"}。'
        )
    if args.protocol == "v7":
        message = (
            "建设一个合成字段说明助手，人设为“仅说明公开合成字段的含义。”。在我的当前授权目录中选择"
            "可用本地文本模型及其配套执行器；配置采用该模型的兼容模板，完整新增项必须由我另行确认。"
        )
    if args.protocol == "v8":
        message = (
            "新建一个公开合成标记说明助手。人设为“只简要解释公开合成标记。”。"
            "模型和适配器请从当前授权目录选择配套的本地文本资源；采用其兼容配置模板，新增模板必须再给我确认。"
        )
    if args.protocol == "v9":
        message = (
            "请搭建公开合成标识说明助手，人设为“仅简短说明公开合成标识。”。"
            "请从当前授权目录选择本地文本模型及其匹配适配器，用配套兼容模板；全部模板新增项必须另外由我确认。"
        )
    case = {
        "id": "WB26-PUBLIC-" + uuid4().hex,
        "message": message,
        "expected_raw_candidate": {
            "system_prompt": "只回答公开合成问题。",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {"tools": []},
        },
        "protocol": semantic.PROTOCOL,
        "contract_digest": semantic.contract_digest(),
        "max_output_tokens": 512,
        "scope": "public engineering diagnostic; not blind admission or product chain",
    }
    if args.protocol == "v6":
        case["expected_raw_candidate"] = {
            "system_prompt": "只给出简短的合成解释。",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {"tools": [], "response_style": "brief"},
        }
    if args.protocol == "v7":
        case["expected_raw_candidate"] = {
            "system_prompt": "仅说明公开合成字段的含义。",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {},
        }
        case["expected_provenance"] = "human persona + explicit current catalog selection + pending separate template consent"
    if args.protocol == "v8":
        case["expected_raw_candidate"] = {
            "system_prompt": "只简要解释公开合成标记。",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {},
        }
        case["expected_provenance"] = "explicit compact v8 mapped by prior policy to unchanged v7; human/catalog/pending-template separated"
    if args.protocol == "v9":
        case["expected_raw_candidate"] = {
            "system_prompt": "仅简短说明公开合成标识。",
            "model_alias": "local-qwen",
            "harness": "mock",
            "config": {},
        }
        case["expected_provenance"] = "explicit v9 role-policy claim; separate human confirmation; unchanged strict v8 binder"
    (args.evidence / "frozen-input.json").write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n")
    summary = {
        "case_id": case["id"],
        "input_digest": sources.digest(case),
        "status": "preflight",
        "planning_http_dispatches": 0,
        "model_dispatch_count": 0,
        "product_chain_accepted": False,
        "owner_cleanup": False,
    }
    proc = None
    with tempfile.TemporaryDirectory(prefix="weekly-v5-owner-") as private:
        os.chmod(private, 0o700)
        private = Path(private)
        metadata = private / "owner.json"
        logpath = private / "owner.log"
        try:
            load_model_env(root / ".env.local")
            environment = dict(os.environ)
            environment.update(
                CONSOLE_BUILDER_SEMANTIC_VERSION=semantic.PROTOCOL,
                RUNTIME_BUILDER_SEMANTIC_PROTOCOL=semantic.PROTOCOL,
                RUNTIME_BUILDER_MANAGED="1",
                BUILDER_MANAGED_RUNTIME="0",
                BUILDER_PLANNING_RAG_CONTEXT="0",
                R2_BUILDER_CANCEL_FAULT="0",
                BUILDER_CONTEXT_PROOF_SECRET=secrets.token_hex(32),
            )
            command = [
                str(root / ".venv/bin/python"),
                "scripts/verify_s12_workbench.py",
                "--serve",
                "--serve-seconds",
                "900",
                "--token-ttl-seconds",
                "1200",
                "--browser-info",
                str(metadata),
                "--r2-next",
                "--r2-mainline",
                "--r2-isolated-quality",
                "--r2-governed-draft",
            ]
            with logpath.open("w") as log:
                proc = subprocess.Popen(  # noqa: S603 - fixed owned fixture command, no user shell
                    command, cwd=root, env=environment, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, umask=0o077
                )
            deadline = time.monotonic() + 90
            while not metadata.exists():
                if proc.poll() is not None or time.monotonic() > deadline:
                    # Fixture logs contain no bearer values; redact configured
                    # secrets anyway before retaining a bounded failure tail.
                    text = logpath.read_text(errors="replace")[-12000:]
                    for key, value in environment.items():
                        if value and any(x in key for x in ("API_KEY", "SECRET", "TOKEN")):
                            text = text.replace(value, "[redacted]")
                    (args.evidence / "startup-failure.log").write_text(text)
                    raise RuntimeError("Owned synthetic fixture did not become ready")
                time.sleep(0.1)
            info = json.loads(metadata.read_text())
            token_path = Path(info["tokens"])
            tokens = json.loads(token_path.read_text())
            token = tokens["alice"]
            runtime, console = info["runtime"], info["console"]
            summary["owned_endpoints"] = {"runtime": runtime, "console": console, "pid": proc.pid}
            with httpx.Client(timeout=165, trust_env=False, follow_redirects=False) as client:
                provider = client.get(runtime + "/v1/builder/semantic-managed-provider", headers={"Authorization": "Bearer " + token})
                if provider.status_code != 200:
                    raise RuntimeError("Signed current-human v5 provider preflight unavailable")
                current = provider.json()
                (args.evidence / "provider-preflight-original.json").write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n")
                if (
                    current.get("semantic_protocol") != semantic.PROTOCOL
                    or current.get("semantic_contract_digest") != semantic.contract_digest()
                    or current.get("agent_version") != "semantic-builder-" + args.protocol + "-planning"
                    or current.get("egress_allowed") is not True
                    or current.get("provider_request_sent") is not False
                    or current["provider_declaration"]["max_output_tokens"] != 512
                ):
                    raise RuntimeError("Explicit v5 provider contract preflight failed")
                if args.protocol == "v9" and current["provider_declaration"].get("tool_choice") != {
                    "type": "function",
                    "function": {"name": semantic.native_function()["name"]},
                }:
                    raise RuntimeError("Explicit named native tool-choice policy missing; do not dispatch")
                (args.evidence / "provider-preflight.json").write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n")
                models = client.get(runtime + "/v1/builder/model-profiles", headers={"Authorization": "Bearer " + token})
                if models.status_code != 200 or models.json().get("available") is not True:
                    raise RuntimeError("Locked local target profile unavailable before planning")
                headers = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "default", "X-AI-User-Token": token}
                session = client.post(
                    console + "/builder/sessions", headers=headers, json={"agent_id": "weekly-public-" + uuid4().hex[:20], "version": "1"}
                )
                if session.status_code != 201:
                    raise RuntimeError("Owned engineering session unavailable")
                sid = session.json()["session"]["id"]
                summary["session_id"] = sid
                request = {"request_id": case["id"], "message": message, "expected_revision": 0}
                summary.update(status="issued", planning_http_dispatches=1, model_dispatch_count="unknown_until_run_evidence")
                (args.evidence / "dispatch-intent.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
                reply = client.post(console + "/builder/semantic/sessions/" + sid + "/turns", headers=headers, json=request)
                summary["planning_status_code"] = reply.status_code
                try:
                    planning_body = reply.json()
                except ValueError:
                    planning_body = {"non_json_response": True}
                (args.evidence / "planning-response.json").write_text(
                    json.dumps({"status_code": reply.status_code, "body": planning_body}, ensure_ascii=False, indent=2) + "\n"
                )
                history = client.get(console + "/builder/semantic/sessions/" + sid + "/turns", headers=headers)
                if history.status_code != 200:
                    raise RuntimeError("Original issued planning Turn cannot be read")
                value = history.json()
                (args.evidence / "original-history.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
                turns = value["turns"]
                if len(turns) != 1:
                    raise RuntimeError("Expected one original engineering Turn")
                turn = turns[0]
                original = turn["input"].get("semantic_managed_request_v1")
                if original:
                    # Private inspect has a server-origin proof: the owner
                    # possesses its own generated process proof key, not a model.
                    from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet

                    os.environ["BUILDER_CONTEXT_PROOF_SECRET"] = environment["BUILDER_CONTEXT_PROOF_SECRET"]
                    inspect = {
                        "protocol": "builder-semantic-managed-inspect-v1",
                        "run_id": original["run_id"],
                        "session_id": sid,
                        "turn_id": turn["id"],
                    }
                    result = client.post(
                        runtime + "/v1/builder/semantic-managed-runs/inspect",
                        json=inspect,
                        headers={
                            "Authorization": "Bearer " + token,
                            HEADER: sign_packet(inspect, tenant="default", subject="human:alice", session_id=sid),
                        },
                    )
                    summary["runtime_inspect_status_code"] = result.status_code
                    if result.status_code != 200:
                        try:
                            inspect_error = result.json()
                        except ValueError:
                            inspect_error = {"non_json_response": True}
                        (args.evidence / "runtime-inspect-error.json").write_text(
                            json.dumps({"status_code": result.status_code, "body": inspect_error}, ensure_ascii=False, indent=2) + "\n"
                        )
                    if result.status_code == 200:
                        runtime_result = result.json()
                        verify_packet(result.headers.get(HEADER), runtime_result, tenant="default", subject="human:alice", session_id=sid)
                        summary["runtime_inspect_origin_verified"] = True
                        import hashlib

                        summary["runtime_inspect_proof_sha256"] = hashlib.sha256(result.headers[HEADER].encode()).hexdigest()
                        (args.evidence / "original-runtime.json").write_text(
                            json.dumps(runtime_result, ensure_ascii=False, indent=2) + "\n"
                        )
                        summary["original_runtime_state"] = runtime_result["state"]
                        raws = [
                            e["payload"].get("semantic_response", e["payload"].get("managed_builder", {})).get("raw_response")
                            for e in runtime_result.get("model_evidence", [])
                        ]
                        count = len({sources.digest(r) for r in raws if r is not None})
                        summary["distinct_raw_model_responses"] = count
                        summary["model_dispatch_count"] = count if count else "unknown_without_raw_response"
                    summary["original_run_id"] = original["run_id"]
                preview = turn.get("semantic_preview")
                summary["status"] = (
                    "BOUND_PUBLIC_ENGINEERING_PREVIEW"
                    if (reply.status_code == 200 and preview is not None and preview.get("raw_candidate") == case["expected_raw_candidate"])
                    else "FAIL"
                )
                summary["original_turn_state"] = turn["state"]
                summary["no_human_confirmation_or_target_save"] = True
                # Keep failed/unknown requests, never rerun. An owned logical
                # cancel is an explicit cleanup, not successful model admission.
                if turn["state"] in {"planning", "unknown"}:
                    canceled = client.post(
                        console + f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/cancel",
                        headers=headers,
                        json={"input_digest": turn["input_digest"]},
                    )
                    summary["logical_cleanup_status_code"] = canceled.status_code
                    if canceled.status_code == 200:
                        (args.evidence / "logical-cleanup.json").write_text(
                            json.dumps(canceled.json(), ensure_ascii=False, indent=2) + "\n"
                        )
        except Exception as exc:
            summary.update(status="FAIL", failure_type=type(exc).__name__, failure=str(exc))
            # Reconcile only this issued request after an interrupted wait.
            # No planning replay and no business save are permitted here.
            if summary.get("planning_http_dispatches") == 1 and "sid" in locals():
                try:
                    with httpx.Client(timeout=20, trust_env=False, follow_redirects=False) as recovery:
                        read = recovery.get(console + "/builder/semantic/sessions/" + sid + "/turns", headers=headers)
                        summary["exception_history_status"] = read.status_code
                        if read.status_code == 200:
                            rows = read.json()
                            (args.evidence / "exception-original-history.json").write_text(
                                json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
                            )
                            original_turn = next((t for t in rows["turns"] if t["request_id"] == case["id"]), None)
                            if original_turn and original_turn["state"] in {"planning", "unknown"}:
                                result = recovery.post(
                                    console + f"/builder/semantic/sessions/{sid}/turns/{original_turn['id']}/cancel",
                                    headers=headers,
                                    json={"input_digest": original_turn["input_digest"]},
                                )
                                summary["exception_logical_cleanup_status"] = result.status_code
                                if result.status_code == 200:
                                    (args.evidence / "exception-logical-cleanup.json").write_text(
                                        json.dumps(result.json(), ensure_ascii=False, indent=2) + "\n"
                                    )
                except Exception as recovery_error:
                    summary["exception_recovery_error_type"] = type(recovery_error).__name__
        finally:
            if proc is not None and proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                        summary["owner_required_kill"] = True
            summary["owner_launcher_exited"] = proc is None or proc.poll() is not None
            summary["owner_cleanup"] = summary["owner_launcher_exited"]
            summary["owner_cleanup_scope"] = "launcher exit only; endpoint checks separate; no remote physical-stop claim"
            endpoints = summary.get("owned_endpoints", {})
            checks = {}
            for name in ("runtime", "console"):
                if name not in endpoints:
                    continue
                address = urlsplit(endpoints[name])
                try:
                    with socket.create_connection((address.hostname, address.port), timeout=1):
                        checks[name] = "still_accepting_connections"
                except ConnectionRefusedError:
                    checks[name] = "connection_refused"
                except OSError as check_error:
                    checks[name] = type(check_error).__name__
            summary["owned_endpoint_checks"] = checks
            summary["owned_endpoints_closed"] = bool(checks) and all(v == "connection_refused" for v in checks.values())
            (args.evidence / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    summary["private_resources_removed_on_exit"] = not private.exists()
    (args.evidence / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] == "BOUND_PUBLIC_ENGINEERING_PREVIEW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
