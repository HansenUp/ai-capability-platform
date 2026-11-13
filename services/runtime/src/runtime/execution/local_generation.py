"""Explicit standalone offline chat using the existing immutable GGUF engine lock.

This is a real model path, without RAG prompts, synthetic replies or inference
caching. The caller retains admission, authorization, input/output gates and logs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from ai_contract import DoneEvent, ErrorEvent, Event, TextEvent, UsageEvent
from runtime.config import settings
from runtime.rag import generative_model as model
from runtime.state.db import AgentVersion

POLICY = "locked-local-chat-v1"
SCHEMA = "local-standalone-generation-v1"


class LocalGenerationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def enabled(agent: AgentVersion) -> bool:
    return "local_generation" in (agent.config or {})


def config_of(agent: AgentVersion) -> dict[str, str] | None:
    if not enabled(agent):
        return None
    raw = (agent.config or {})["local_generation"]
    if (
        not isinstance(raw, dict)
        or set(raw) != {"policy", "model_digest"}
        or raw.get("policy") != POLICY
        or not isinstance(raw.get("model_digest"), str)
        or re.fullmatch(r"[0-9a-f]{64}", raw["model_digest"]) is None
    ):
        raise LocalGenerationError("LOCAL_GENERATION_CONFIG_INVALID", "explicit locked local generation policy required")
    return dict(raw)


def validate(agent: AgentVersion) -> dict[str, Any] | None:
    cfg = config_of(agent)
    if cfg is None:
        return None
    if os.environ.get("RUNTIME_LOCAL_GENERATION") != "1" or settings.runtime_env != "dev":
        raise LocalGenerationError("LOCAL_GENERATION_DISABLED", "explicit development local generation profile required")
    raw = agent.config or {}
    # The runner uses its platform-owned Mock lifecycle, replacing only model
    # inference. This does not grant that adapter permission to bypass model gates.
    if agent.harness != "mock" or raw.get("data_class", "public") != "public":
        raise LocalGenerationError("LOCAL_GENERATION_UNSUPPORTED", "standalone local generation requires public platform mock lifecycle")
    if (
        raw.get("tools", []) != []
        or any(
            key in raw
            for key in (
                "rag",
                "synthetic_rag",
                "retrieval_config",
                "knowledge",
                "retrieval",
                "draft_tools",
                "quality_tools",
            )
        )
        or any(
            raw.get(key)
            for key in (
                "skills",
                "hooks",
                "discovery",
                "summaries",
                "user_input",
                "resource_mounts",
                "model_versions",
            )
        )
    ):
        raise LocalGenerationError("LOCAL_GENERATION_UNSUPPORTED", "standalone local chat cannot mix tools, RAG or auxiliary model paths")
    try:
        return model.verify_model(cfg["model_digest"])
    except model.GenerativeModelError as exc:
        raise LocalGenerationError("LOCAL_GENERATION_MODEL_UNAVAILABLE", "locked local model unavailable or invalid") from exc


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "bounded nonempty plain chat text required")
    if any(marker in value for marker in ("<|im_start|>", "<|im_end|>", "<|endoftext|>")):
        raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "reserved model delimiter in chat input")
    return value


def prompt_parts(agent: AgentVersion, messages: list[dict[str, Any]]) -> list[tuple[str, str]]:
    persona = agent.system_prompt or "你是一个有帮助的中文助手。"
    persona = _text(persona, 4000)
    if not isinstance(messages, list) or not 1 <= len(messages) <= 16:
        raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "one to sixteen plain chat messages required")
    parts = [("framing", "<|im_start|>system\n"), ("system", persona), ("framing", "<|im_end|>\n")]
    for index, item in enumerate(messages):
        role = "user" if index % 2 == 0 else "assistant"
        if not isinstance(item, dict) or set(item) != {"role", "content"} or item["role"] != role:
            raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "alternating user and assistant plain messages required")
        parts.extend([("framing", f"<|im_start|>{role}\n"), ("history", _text(item["content"], 6000)), ("framing", "<|im_end|>\n")])
    if len(messages) % 2 == 0:
        raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "chat must end with a user message")
    parts.append(("framing", "<|im_start|>assistant\n"))
    if len("".join(text for _, text in parts)) > 12000:
        raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "whole chat exceeds bounded input length")
    return parts


def evidence(agent: AgentVersion, messages: list[dict[str, Any]]) -> dict[str, Any]:
    from runtime.quality.common import digest

    cfg = config_of(agent)
    if cfg is None:
        raise LocalGenerationError("LOCAL_GENERATION_CONFIG_INVALID", "local generation configuration absent")
    return {
        "schema": SCHEMA,
        **cfg,
        "prompt_sha256": digest("".join(text for _, text in prompt_parts(agent, messages))),
        "fresh_inference": True,
        "offline": True,
        "billing": "unknown",
    }


RECEIPT_PROTOCOL = "local-cli-execution-receipt-v1"
GENERATION_FLAGS = [
    "-n",
    "256",
    "-c",
    "2048",
    "-t",
    "1",
    "-tb",
    "1",
    "-ngl",
    "0",
    "--device",
    "none",
    "--no-kv-offload",
    "--no-op-offload",
    "--temp",
    "0",
    "--seed",
    "42",
    "--offline",
    "--no-conversation",
    "--no-display-prompt",
    "--no-context-shift",
    "--no-warmup",
    "--no-escape",
    "--simple-io",
    "--color",
    "off",
    "--log-colors",
    "off",
    "--perf",
]
TOKENIZER_FLAGS = ["--ids", "--offline", "--no-escape"]


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _canonical_digest(value: Any) -> str:
    return _sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def _normalized_argv(spec: dict, executable: str, flags: list[str]) -> list[str]:
    return ["$SNAPSHOT/" + spec[executable], "-m", "$SNAPSHOT/" + spec["weight"], "-f", "$PROMPT", *flags]


def _normalize_actual_argv(args: list[str], snapshot: Path, prompt: Path) -> list[str]:
    return [
        "$PROMPT"
        if item == str(prompt)
        else "$SNAPSHOT/" + item[len(str(snapshot)) + 1 :]
        if item.startswith(str(snapshot) + "/")
        else item
        for item in args
    ]


def _artifacts(spec: dict) -> dict[str, str]:
    return {
        name: spec["files"][spec[key]]["sha256"]
        for name, key in (("engine", "executable"), ("tokenizer", "tokenizer_executable"), ("weight", "weight"))
    }


def validate_execution_receipt(
    value: Any, *, formatted: str, expected_manifest: str, expected_spec: dict, output_text: str, usage: dict
) -> None:
    """Validate against independently loaded snapshot/input/lock, not self hashes alone.

    This validates archived bindings; it is not remote attestation or origin proof.
    Legacy request evidence and existing quality interpretation are unchanged.
    """
    required = {
        "protocol",
        "manifest_digest",
        "model_id",
        "prompt_file_sha256",
        "prompt_file_bytes",
        "prompt_text_canonical_digest",
        "artifact_sha256",
        "artifact_evidence",
        "tokenizer_argv",
        "generation_argv",
        "tokenizer_ids_sha256",
        "tokenizer_token_count",
        "process_returncode",
        "input_tokens",
        "output_tokens",
        "stdout_sha256",
        "text_sha256",
        "output_normalization",
        "receipt_digest",
    }

    def require(condition):
        if not condition:
            raise LocalGenerationError("LOCAL_GENERATION_RECEIPT_INVALID", "actual CLI receipt binding differs")

    require(type(value) is dict and set(value) == required)
    expected = {
        "protocol": RECEIPT_PROTOCOL,
        "manifest_digest": expected_manifest,
        "model_id": expected_spec["model_id"],
        "prompt_file_sha256": _sha(formatted.encode("utf-8")),
        "prompt_file_bytes": len(formatted.encode("utf-8")),
        "prompt_text_canonical_digest": _canonical_digest(formatted),
        "artifact_sha256": _artifacts(expected_spec),
        "artifact_evidence": "verified-snapshot-manifest",
        "tokenizer_argv": _normalized_argv(expected_spec, "tokenizer_executable", TOKENIZER_FLAGS),
        "generation_argv": _normalized_argv(expected_spec, "executable", GENERATION_FLAGS),
        "process_returncode": 0,
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "text_sha256": _sha(output_text.encode("utf-8")),
        "output_normalization": "strip-end-marker-and-outer-whitespace-v1",
    }
    require(all(value[k] == v and type(value[k]) is type(v) for k, v in expected.items()))
    require(type(value["tokenizer_token_count"]) is int and 0 < value["tokenizer_token_count"] < 1792)
    require(all(type(value[k]) is int and value[k] >= 0 for k in ("input_tokens", "output_tokens")))
    require(value["input_tokens"] + 256 < 2048 and value["output_tokens"] < 256)
    require(
        all(
            type(value[k]) is str and re.fullmatch(r"[a-f0-9]{64}", value[k]) is not None
            for k in ("stdout_sha256", "tokenizer_ids_sha256", "receipt_digest")
        )
    )
    require(value["receipt_digest"] == _canonical_digest({k: v for k, v in value.items() if k != "receipt_digest"}))


def _generate(formatted: str, manifest: str) -> dict[str, Any]:
    spec = model.verify_model(manifest)
    with model._inference_slot(), tempfile.TemporaryDirectory(prefix="standalone-generation-") as temporary:
        snapshot = Path(temporary) / "model"
        model._snapshot(str(model._root()), snapshot, spec)
        prompt = Path(temporary) / "prompt.txt"
        prompt.write_text(formatted, encoding="utf-8")
        original_bytes = formatted.encode("utf-8")

        def check_prompt():
            actual = prompt.read_bytes()
            if actual != original_bytes:
                raise LocalGenerationError("LOCAL_GENERATION_PROMPT_CHANGED", "actual CLI prompt file changed")
            return actual

        actual_bytes = check_prompt()
        environment = {"PATH": "/usr/bin:/bin", "HOME": temporary, "TMPDIR": temporary, "LC_ALL": "en_US.UTF-8"}
        tokenizer_argv = [
            str(snapshot / spec["tokenizer_executable"]),
            "-m",
            str(snapshot / spec["weight"]),
            "-f",
            str(prompt),
            *TOKENIZER_FLAGS,
        ]
        tokenized = model._run(tokenizer_argv, environment)
        check_prompt()
        try:
            ids = json.loads(tokenized.stdout.strip())
        except ValueError as exc:
            raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "local tokenizer evidence unavailable") from exc
        if tokenized.returncode or not isinstance(ids, list) or not ids or not all(type(item) is int for item in ids):
            raise LocalGenerationError("LOCAL_GENERATION_INPUT_INVALID", "local tokenizer evidence invalid")
        if len(ids) + 256 >= 2048:
            raise LocalGenerationError("LOCAL_GENERATION_CONTEXT_EXCEEDED", "whole chat exceeds local context budget; no truncation")
        generation_argv = [str(snapshot / spec["executable"]), "-m", str(snapshot / spec["weight"]), "-f", str(prompt), *GENERATION_FLAGS]
        result = model._run(generation_argv, environment)
        check_prompt()
        actual_tokenizer_argv = _normalize_actual_argv(tokenizer_argv, snapshot, prompt)
        actual_generation_argv = _normalize_actual_argv(generation_argv, snapshot, prompt)
    inp = re.search(r"prompt eval time\s*=.*?/\s*(\d+)\s*tokens", result.stderr)
    out = re.search(r"(?<!prompt )eval time\s*=.*?/\s*(\d+)\s*runs", result.stderr)
    text = re.sub(r"\s*\[end of text\]\s*$", "", result.stdout.strip()).strip()
    if result.returncode or not inp or not out or not text or len(text) > 8000:
        raise LocalGenerationError("LOCAL_GENERATION_FAILED", "local inference returned invalid text or token evidence")
    if int(inp[1]) + 256 >= 2048 or int(out[1]) >= 256:
        raise LocalGenerationError("LOCAL_GENERATION_INCOMPLETE", "local model did not complete within fixed token budget")
    receipt = {
        "protocol": RECEIPT_PROTOCOL,
        "manifest_digest": manifest,
        "model_id": spec["model_id"],
        "prompt_file_sha256": _sha(actual_bytes),
        "prompt_file_bytes": len(actual_bytes),
        "prompt_text_canonical_digest": _canonical_digest(formatted),
        "artifact_sha256": _artifacts(spec),
        "artifact_evidence": "verified-snapshot-manifest",
        "tokenizer_argv": actual_tokenizer_argv,
        "generation_argv": actual_generation_argv,
        "tokenizer_ids_sha256": _canonical_digest(ids),
        "tokenizer_token_count": len(ids),
        "process_returncode": result.returncode,
        "input_tokens": int(inp[1]),
        "output_tokens": int(out[1]),
        "stdout_sha256": _sha(result.stdout.encode("utf-8")),
        "text_sha256": _sha(text.encode("utf-8")),
        "output_normalization": "strip-end-marker-and-outer-whitespace-v1",
    }
    receipt["receipt_digest"] = _canonical_digest(receipt)
    validate_execution_receipt(
        receipt,
        formatted=formatted,
        expected_manifest=manifest,
        expected_spec=spec,
        output_text=text,
        usage={"input_tokens": int(inp[1]), "output_tokens": int(out[1])},
    )
    return {
        "text": text,
        "input_tokens": int(inp[1]),
        "output_tokens": int(out[1]),
        "model": spec["model_id"],
        "execution_receipt": receipt,
    }


async def complete(agent: AgentVersion, messages: list[dict[str, Any]]) -> dict[str, Any]:
    validate(agent)
    cfg = config_of(agent)
    if cfg is None:
        raise LocalGenerationError("LOCAL_GENERATION_CONFIG_INVALID", "local generation configuration absent")
    formatted = "".join(text for _, text in prompt_parts(agent, messages))
    cancel = threading.Event()

    def worker() -> dict[str, Any]:
        model._thread_state.cancel = cancel
        try:
            return _generate(formatted, cfg["model_digest"])
        finally:
            model._thread_state.cancel = None

    task = asyncio.create_task(asyncio.to_thread(worker))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        cancel.set()
        try:
            await asyncio.shield(task)
        except (ValueError, OSError, asyncio.CancelledError):
            pass
        raise
    except model.GenerativeModelError as exc:
        raise LocalGenerationError(exc.code.replace("RAG_GENERATIVE", "LOCAL_GENERATION"), str(exc)) from exc
    except OSError as exc:
        raise LocalGenerationError("LOCAL_GENERATION_FAILED", "local inference artifacts unavailable") from exc


async def turn(agent: AgentVersion, messages: list[dict[str, Any]], run_id: str) -> AsyncGenerator[Event, None]:
    try:
        output = await complete(agent, messages)
    except LocalGenerationError as exc:
        yield ErrorEvent(code=exc.code, message=str(exc))
        yield DoneEvent(run_id=run_id, stop_reason="error")
        return
    yield TextEvent(delta=output["text"])
    yield UsageEvent(model=output["model"], input_tokens=output["input_tokens"], output_tokens=output["output_tokens"])
    yield DoneEvent(run_id=run_id, stop_reason="end_turn")
