#!/usr/bin/env python3
"""One synthetic request per configured service; never a product/admission test.

Run with the Runtime and contract packages installed and credentials provided in
environment variables. Only safe structural receipts are written; API keys and
provider error bodies are never serialized. No automatic retries.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from runtime.llm.external_validation_v1 import (
    ExternalValidationClient,
    ExternalValidationError,
    ValidationConfig,
)


async def verify() -> dict:
    config = ValidationConfig.from_env()
    captured = []
    client = ExternalValidationClient(config, response_observer=captured.append)
    cases = (
        ("chat", lambda: client.chat(
            [{"role": "user", "content": "合成连通性测试，只回答：验证成功"}],
            max_tokens=64, enable_thinking=False)),
        ("embedding", lambda: client.embed(["合成测试：助手权限配置", "合成测试：知识问答"])),
        ("rerank", lambda: client.rerank(
            "合成测试：配置助手权限", ["助手权限需要明确授权范围。", "合成测试天气晴。"])),
    )
    rows = []
    for kind, invoke in cases:
        captured.clear()
        try:
            body = await invoke()
            row = {"kind": kind, "status": "PASS", "attempts": 1,
                   "response_sha256": hashlib.sha256(json.dumps(
                       body, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()}
            if kind == "embedding":
                row["dimensions"] = [len(v["embedding"]) for v in body["data"]]
            if kind == "rerank":
                row["ranked_indexes"] = [v["index"] for v in body["results"]]
            if kind == "chat":
                row["finish_reason"] = body["choices"][0]["finish_reason"]
            rows.append(row)
        except ExternalValidationError as exc:
            row = {"kind": kind, "status": "FAIL", "code": exc.code,
                   "outcome": exc.outcome, "attempts": 1}
            if captured:
                row["raw_response"] = captured[-1]
            rows.append(row)
    return {"scope": "synthetic transport and response structure only",
            "product_chain_accepted": False, "model_qualified": False,
            "quality_gates_changed": False, "results": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    if args.env_file:
        from local_validation_env import load_model_env
        load_model_env(args.env_file)
    if args.output.exists():
        parser.error("refusing to overwrite a consumed diagnostic")
    try:
        receipt = asyncio.run(verify())
    except ExternalValidationError as exc:
        receipt = {"status": "FAIL", "code": exc.code, "outcome": exc.outcome}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        output.write(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    # Complete provider bodies belong only in the explicit evidence file.
    printed = {**receipt}
    if "results" in printed:
        printed["results"] = [{k: v for k, v in row.items() if k != "raw_response"}
                              for row in printed["results"]]
    print(json.dumps(printed, ensure_ascii=False))
    return 0 if receipt.get("results") and all(r["status"] == "PASS" for r in receipt["results"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
