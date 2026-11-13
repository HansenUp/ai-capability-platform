"""Locked, offline CPU GGUF generation. Downloads belong to the explicit prep CLI."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from runtime.quality.common import digest


class GenerativeModelError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _source_root() -> Path:
    return Path(__file__).resolve().parents[5]


def _root() -> Path:
    return Path(os.environ.get("RUNTIME_RAG_GENERATIVE_ROOT", str(_source_root() / ".local/rag-models/generator"))).resolve()


def public_manifest() -> dict[str, Any]:
    try:
        spec = json.loads((_source_root() / "docs/models/rag-generative-model.json").read_text())
        if not isinstance(spec, dict) or spec["protocol"] != "local-generative-gguf-lock-v1":
            raise ValueError("invalid lock protocol")
        if not re.fullmatch(r"[0-9a-f]{40}", spec["revision"]):
            raise ValueError("invalid revision")
        if digest({k: v for k, v in spec.items() if k != "manifest_digest"}) != spec["manifest_digest"]:
            raise ValueError("invalid manifest digest")
        if spec["parameters"] != {
            "temperature": 0, "seed": 42, "context_tokens": 2048, "max_output_tokens": 256,
            "threads": 1, "gpu_layers": 0, "timeout_seconds": 60, "prompt_template": "chatml-v1",
            "context_shift": False, "offline": True, "device": "none", "kv_offload": False, "op_offload": False,
        }:
            raise ValueError("unsupported inference parameters")
        if (spec["executable"] != "engine/llama-completion" or spec["weight"] != "qwen2.5-0.5b-instruct-q4_k_m.gguf"
                or spec["tokenizer_executable"] != "engine/llama-tokenize"):
            raise ValueError("invalid inference artifacts")
        if not isinstance(spec["model_id"], str) or not spec["model_id"] or not isinstance(spec["files"], dict):
            raise ValueError("invalid model metadata")
        for name, record in spec["files"].items():
            path = Path(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name or not name:
                raise ValueError("invalid model path")
            if type(record["size"]) is not int or record["size"] < 1 or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"]):
                raise ValueError("invalid artifact binding")
        if not {spec["executable"], spec["weight"], spec["tokenizer_executable"]}.issubset(spec["files"]):
            raise ValueError("missing artifacts")
        return spec
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise GenerativeModelError("RAG_GENERATIVE_MODEL_UNAVAILABLE", "local generative model lock invalid") from exc


def verify_model(expected_digest: str) -> dict[str, Any]:
    spec = public_manifest()
    if spec["manifest_digest"] != expected_digest:
        raise GenerativeModelError("RAG_GENERATIVE_MODEL_INVALID", "bound generative model manifest changed")
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise GenerativeModelError("RAG_GENERATIVE_MODEL_UNAVAILABLE", "locked local runtime requires Darwin arm64")
    try:
        for name, record in spec["files"].items():
            path = _root() / name
            if path.is_symlink() or not path.resolve().is_relative_to(_root()) or not path.is_file():
                raise GenerativeModelError("RAG_GENERATIVE_MODEL_UNAVAILABLE", "local generative artifacts unavailable")
            if path.stat().st_size != record["size"]:
                raise GenerativeModelError("RAG_GENERATIVE_MODEL_INVALID", "local generative artifact size changed")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                    raise GenerativeModelError("RAG_GENERATIVE_MODEL_INVALID", "local generative artifact digest changed")
        # Unlocked dylibs in this search directory could otherwise be loaded by dyld.
        actual = {f"engine/{p.name}" for p in (_root() / "engine").iterdir() if p.is_file()}
        if actual != {name for name in spec["files"] if name.startswith("engine/")}:
            raise GenerativeModelError("RAG_GENERATIVE_MODEL_INVALID", "unlocked local runtime artifact")
    except OSError as exc:
        raise GenerativeModelError("RAG_GENERATIVE_MODEL_UNAVAILABLE", "local generative artifacts unavailable") from exc
    return spec


def model_catalog() -> dict[str, Any]:
    spec = public_manifest()
    try:
        verify_model(spec["manifest_digest"])
    except GenerativeModelError:
        return {**spec, "available": False}
    return {**spec, "available": True}


_mutex = threading.Lock()
_thread_state = threading.local()


def render_prompt(prompt: str) -> str:
    return (
        "<|im_start|>system\n你是严谨的中文知识问答助手。仅依据给定资料回答。<|im_end|>\n"
        "<|im_start|>user\n" + prompt + "<|im_end|>\n<|im_start|>assistant\n"
    )


def _run(command: list[str], environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    cancel = getattr(_thread_state, "cancel", None)
    if cancel is not None and cancel.is_set():
        raise GenerativeModelError("RAG_GENERATIVE_CANCELLED", "local generation cancelled")
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,  # noqa: S603 - locked local executable, no shell
                               stderr=subprocess.PIPE, text=True, env=environment)
    deadline = getattr(_thread_state, "deadline", None) or time.monotonic() + 60
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise GenerativeModelError("RAG_GENERATIVE_CANCELLED", "local generation cancelled")
            if time.monotonic() >= deadline:
                raise GenerativeModelError("RAG_GENERATIVE_TIMEOUT", "local generative inference timed out")
            try:
                stdout, stderr = process.communicate(timeout=0.1)
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                continue
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate()


@contextmanager
def _inference_slot() -> Iterator[None]:
    deadline = time.monotonic() + 60
    cancel = getattr(_thread_state, "cancel", None)
    while not _mutex.acquire(timeout=0.1):
        if cancel is not None and cancel.is_set():
            raise GenerativeModelError("RAG_GENERATIVE_CANCELLED", "local generation cancelled while queued")
        if time.monotonic() >= deadline:
            raise GenerativeModelError("RAG_GENERATIVE_TIMEOUT", "local generation queue timed out")
    _thread_state.deadline = deadline
    try:
        yield
    finally:
        _thread_state.deadline = None
        _mutex.release()


def _snapshot(root: str, destination: Path, spec: dict[str, Any]) -> None:
    """CLI reads a private verified copy, not mutable source paths after hashing."""
    for name, record in spec["files"].items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with (Path(root) / name).open("rb") as source, target.open("wb") as output:
            shutil.copyfileobj(source, output, length=1024 * 1024)
        with target.open("rb") as stream:
            if target.stat().st_size != record["size"] or hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                raise GenerativeModelError("RAG_GENERATIVE_MODEL_INVALID", "generative artifact changed during snapshot")
        target.chmod(0o500 if name.startswith("engine/") else 0o400)


@lru_cache(maxsize=128)
def _generate_cached(root: str, manifest: str, prompt: str) -> tuple[str, int, int, str]:
    spec = verify_model(manifest)
    # Explicit text template, never evaluates a model-supplied Jinja or remote code.
    formatted = render_prompt(prompt)
    with _inference_slot(), tempfile.TemporaryDirectory(prefix="rag-generative-") as temporary:
        snapshot = Path(temporary) / "model"
        try:
            _snapshot(root, snapshot, spec)
        except OSError as exc:
            raise GenerativeModelError("RAG_GENERATIVE_MODEL_UNAVAILABLE", "local artifacts changed before inference") from exc
        prompt_path = Path(temporary) / "prompt.txt"
        prompt_path.write_text(formatted)
        command = [
            str(snapshot / spec["executable"]), "-m", str(snapshot / spec["weight"]),
            "-f", str(prompt_path), "-n", "256", "-c", "2048", "-t", "1", "-tb", "1",
            "-ngl", "0", "--device", "none", "--no-kv-offload", "--no-op-offload",
            "--temp", "0", "--seed", "42", "--offline", "--no-conversation",
            "--no-display-prompt", "--no-context-shift", "--no-warmup", "--no-escape", "--simple-io",
            "--color", "off", "--log-colors", "off", "--perf",
        ]
        # Do not inherit LLAMA_ARG_*, DYLD_*, proxy/token settings or user config.
        environment = {"PATH": "/usr/bin:/bin", "HOME": temporary, "TMPDIR": temporary, "LC_ALL": "en_US.UTF-8"}
        try:
            # The same GGUF tokenizer counts the whole ChatML prompt before any
            # generation. Never truncate a source/persona/question to fit context.
            tokenized = _run([
                str(snapshot / spec["tokenizer_executable"]), "-m", str(snapshot / spec["weight"]),
                "-f", str(prompt_path), "--ids", "--offline", "--no-escape",
            ], environment)
            try:
                ids = json.loads(tokenized.stdout.strip())
            except (TypeError, ValueError) as exc:
                raise GenerativeModelError("RAG_GENERATIVE_INPUT_INVALID", "local token evidence unavailable") from exc
            if tokenized.returncode or not isinstance(ids, list) or not all(type(item) is int for item in ids):
                raise GenerativeModelError("RAG_GENERATIVE_INPUT_INVALID", "local prompt tokenization unavailable")
            if len(ids) + 256 >= 2048:
                raise GenerativeModelError("RAG_GENERATIVE_CONTEXT_EXCEEDED", "full prompt exceeds local context budget")
            result = _run(command, environment)
        except OSError as exc:
            raise GenerativeModelError("RAG_GENERATIVE_INFERENCE_FAILED", "local generative runtime unavailable") from exc
    if result.returncode != 0:
        raise GenerativeModelError("RAG_GENERATIVE_INFERENCE_FAILED", "local generative inference failed")
    input_match = re.search(r"prompt eval time\s*=.*?/\s*(\d+)\s*tokens", result.stderr)
    output_match = re.search(r"(?<!prompt )eval time\s*=.*?/\s*(\d+)\s*runs", result.stderr)
    if not input_match or not output_match:
        raise GenerativeModelError("RAG_GENERATIVE_INFERENCE_FAILED", "local inference token evidence unavailable")
    input_tokens, output_tokens = int(input_match[1]), int(output_match[1])
    text = result.stdout.strip()
    text = re.sub(r"\s*\[end of text\]\s*$", "", text).strip()
    if not text or len(text) > 8000 or input_tokens + 256 >= 2048:
        raise GenerativeModelError("RAG_GENERATIVE_INFERENCE_FAILED", "empty or oversized local generation")
    return text, input_tokens, output_tokens, "length" if output_tokens >= 256 else "stop"


def generate(prompt: str, expected_digest: str) -> dict[str, Any]:
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 6000:
        raise GenerativeModelError("RAG_GENERATIVE_INPUT_INVALID", "bounded nonempty generation prompt required")
    if any(marker in prompt for marker in ("<|im_start|>", "<|im_end|>", "<|endoftext|>")):
        raise GenerativeModelError("RAG_GENERATIVE_INPUT_INVALID", "reserved generation delimiter in input")
    verify_model(expected_digest)  # A warm inference cache never bypasses artifact integrity.
    text, input_tokens, output_tokens, finish_reason = _generate_cached(str(_root()), expected_digest, prompt)
    return {"text": text, "input_tokens": input_tokens, "output_tokens": output_tokens, "finish_reason": finish_reason}


async def generate_async(prompt: str, expected_digest: str) -> dict[str, Any]:
    cancel = threading.Event()

    def worker() -> dict[str, Any]:
        _thread_state.cancel = cancel
        try:
            return generate(prompt, expected_digest)
        finally:
            _thread_state.cancel = None

    task = asyncio.create_task(asyncio.to_thread(worker))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        cancel.set()
        try:
            await asyncio.shield(task)
        except (GenerativeModelError, asyncio.CancelledError):
            pass
        raise
