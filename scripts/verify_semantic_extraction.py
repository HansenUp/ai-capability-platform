#!/usr/bin/env python3
"""Consume a frozen synthetic bundle once; keep exact model output and failures.

This is a diagnostic consumer, never a Session/Run or an authorized proposal.
The output cannot be saved/published. It establishes source expressiveness only.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as semantic
from runtime.llm.external_validation_v1 import ExternalValidationClient, ExternalValidationError, ValidationConfig


async def extract(bundle: dict, protocol: str = "v1") -> dict:
    if protocol == "v2":
        from ai_contract import builder_semantic_extract_v2 as semantic_api
    elif protocol == "v3":
        from ai_contract import builder_semantic_extract_v3 as semantic_api
    elif protocol == "v4":
        from ai_contract import builder_semantic_extract_v4 as semantic_api
    else:
        semantic_api = semantic
    result = {"semantic_contract_digest": semantic_api.contract_digest(),
              "product_chain_accepted": False, "model_qualified": False,
              "attempts": 0, "source_sha256": sources.digest(bundle)}
    try:
        catalog = sources.source_catalog(bundle)
        if hasattr(semantic_api, "planning_source"):
            catalog = semantic_api.planning_source(bundle)
        client = ExternalValidationClient(ValidationConfig.from_env(),
            response_observer=lambda body: result.update(raw_response=body))
        result["attempts"] = 1
        response = await client.chat(
        [{"role": "system", "content": semantic_api.extraction_instructions()},
         {"role": "user", "content": sources.canonical(catalog)}],
        max_tokens=512, enable_thinking=False,
        tools=[{"type": "function", "function": semantic_api.native_function()}],
        )
    except ExternalValidationError as exc:
        result.update(status="FAIL", code=exc.code, outcome=exc.outcome)
        return result
    # Raw values remain intact even when binding fails. Never clean JSON, strip
    # fences, retry or fill missing fields to make an answer pass.
    result["raw_response"] = response
    try:
        message = response["choices"][0]["message"]
        calls = message.get("tool_calls")
        if not isinstance(calls, list) or len(calls) != 1:
            raise ValueError("exactly one extraction call required")
        function = calls[0]["function"]
        if function["name"] != semantic_api.native_function()["name"]:
            raise ValueError("unexpected extraction function")
        # The contract parser rejects duplicate JSON keys and nonfinite values.
        arguments = semantic_api.parse_model_arguments(function["arguments"])
        result["binding"] = semantic_api.bind_untrusted_extraction(bundle, arguments)
        result["status"] = "BOUND_UNTRUSTED_PREVIEW" if result["binding"]["candidate_preview"] else "CLARIFY"
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        result.update(status="FAIL", failure_type=type(exc).__name__)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--protocol", choices=["v1", "v2", "v3", "v4"], default="v1")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    if args.env_file:
        from local_validation_env import load_model_env
        load_model_env(args.env_file)
    if args.output.exists():
        parser.error("refusing to overwrite a consumed diagnostic")
    original = args.input.read_bytes()
    try:
        bundle = semantic.parse_model_arguments(original.decode("utf-8"))
        result = asyncio.run(extract(bundle, args.protocol))
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        result = {"status": "FAIL", "attempts": 0, "failure_type": type(exc).__name__}
    result["input_file_sha256"] = hashlib.sha256(original).hexdigest()
    result["input_unchanged"] = args.input.read_bytes() == original
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        output.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k not in {"raw_response", "binding"}}, ensure_ascii=False))
    return 0 if result["status"] == "BOUND_UNTRUSTED_PREVIEW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
