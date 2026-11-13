"""One explicitly selected, independently locked Builder model; no network fallback."""
from __future__ import annotations

import hashlib
import json
import os
import platform
from pathlib import Path
from typing import Any

from runtime.rag import generative_model as original

MODEL = "qwen2.5-7b"
POLICY = "builder-qwen7b-native-schema-v1"


def source_root() -> Path:
    return Path(__file__).resolve().parents[5]


def root() -> Path:
    return Path(os.environ.get("RUNTIME_BUILDER_MODEL_ROOT", str(source_root() / ".local/builder-models/qwen2.5-7b"))).resolve()


def manifest() -> dict[str, Any]:
    spec = json.loads((source_root() / "docs/models/builder-planner-qwen7b.json").read_text())
    encoded = json.dumps({k: v for k, v in spec.items() if k != "manifest_digest"},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != spec.get("manifest_digest"):
        raise ValueError("Builder model lock digest invalid")
    if (spec.get("protocol") != "builder-planner-gguf-lock-v1" or spec.get("license") != "apache-2.0"
            or spec.get("revision") != "bb5d59e06d9551d752d08b292a50eb208b07ab1f"
            or spec.get("model_id") != "Qwen/Qwen2.5-7B-Instruct-GGUF"
            or spec.get("weight") != "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"):
        raise ValueError("unsupported Builder model identity")
    expected = {"temperature": 0, "seed": 42, "context_tokens": 4096, "max_output_tokens": 512,
                "threads": 4, "gpu_layers": 0, "timeout_seconds": 90, "prompt_template": "chatml-v1",
                "native_json_schema": True, "offline": True, "context_shift": False, "device": "none",
                "kv_offload": False, "op_offload": False}
    if spec.get("parameters") != expected:
        raise ValueError("Builder model inference policy changed")
    old = original.public_manifest()
    if (spec.get("engine_origin_manifest_digest") != old["manifest_digest"]
            or spec.get("executable") != old["executable"] or spec.get("tokenizer_executable") != old["tokenizer_executable"]):
        raise ValueError("Builder engine origin invalid")
    old_files = {k: v for k, v in old["files"].items() if k.startswith("engine/")}
    if {k: v for k, v in spec["files"].items() if k.startswith("engine/")} != old_files:
        raise ValueError("Builder engine artifacts changed")
    required = set(old_files) | {"LICENSE", spec["weight"], "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf"}
    if set(spec["files"]) != required:
        raise ValueError("Builder artifact set invalid")
    return spec


def verify() -> dict[str, Any]:
    spec = manifest()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise ValueError("locked Builder runtime requires Darwin arm64")
    directory = root()
    for name, record in spec["files"].items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(directory):
            raise ValueError("Builder model artifact unavailable")
        if path.stat().st_size != record["size"]:
            raise ValueError("Builder model artifact size changed")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                raise ValueError("Builder model artifact digest changed")
    if {"engine/" + p.name for p in (directory / "engine").iterdir() if p.is_file()} != {
            name for name in spec["files"] if name.startswith("engine/")}:
        raise ValueError("unlocked Builder engine library")
    return spec
