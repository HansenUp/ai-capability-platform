"""Explicit independently locked 14B candidate. Never downloads or falls back."""
from __future__ import annotations

import hashlib
import json
import os
import platform
from pathlib import Path
from typing import Any

from runtime.execution.builder_model import source_root
from runtime.rag import generative_model as original

MODEL = "qwen2.5-14b"
POLICY = "builder-qwen14b-native-schema-v1"
OFFICIAL_FILES = {
    "qwen2.5-14b-instruct-q4_k_m-00001-of-00003.gguf": {"size": 3991999872, "sha256": "a09ea5e7b1eafb1b30b241726c3cc3c905c96f14ad41e246ffa5f44e53904f68"},
    "qwen2.5-14b-instruct-q4_k_m-00002-of-00003.gguf": {"size": 3989373504, "sha256": "21b9457d079680d284e90ef69607c4b2d8ef64a09d4729cb7b5e1357bdba41ae"},
    "qwen2.5-14b-instruct-q4_k_m-00003-of-00003.gguf": {"size": 1006737120, "sha256": "c8d37006760a387a35216e070e6664d7da927f10be8eb870fef2e3d4833d9976"},
}


def root() -> Path:
    return Path(os.environ.get("RUNTIME_BUILDER_MODEL_ROOT", str(source_root() / ".local/builder-models/qwen2.5-14b"))).resolve()


def manifest() -> dict[str, Any]:
    spec = json.loads((source_root() / "docs/models/builder-planner-qwen14b.json").read_text())
    encoded = json.dumps({k: v for k, v in spec.items() if k != "manifest_digest"}, ensure_ascii=False,
                         sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != spec.get("manifest_digest"):
        raise ValueError("14B Builder lock digest invalid")
    if (spec.get("protocol") != "builder-planner-gguf-lock-v1" or spec.get("license") != "apache-2.0"
            or spec.get("revision") != "b466e1f8c07172155743e8e1307507d8a4f91fbd"
            or spec.get("model_id") != "Qwen/Qwen2.5-14B-Instruct-GGUF"
            or spec.get("weight") != next(iter(OFFICIAL_FILES))):
        raise ValueError("unsupported 14B Builder identity")
    expected = {"temperature": 0, "seed": 42, "context_tokens": 4096, "max_output_tokens": 512,
                "threads": 4, "gpu_layers": 0, "timeout_seconds": 180, "prompt_template": "chatml-v1",
                "native_json_schema": True, "offline": True, "context_shift": False, "device": "none",
                "kv_offload": False, "op_offload": False}
    if spec.get("parameters") != expected:
        raise ValueError("14B Builder inference policy differs")
    old = original.public_manifest()
    engine_files = {k: v for k, v in old["files"].items() if k.startswith("engine/")}
    if (spec.get("engine_origin_manifest_digest") != old["manifest_digest"]
            or spec.get("executable") != old["executable"]
            or spec.get("tokenizer_executable") != old["tokenizer_executable"]):
        raise ValueError("14B Builder engine origin differs")
    expected_files = {**engine_files, **OFFICIAL_FILES, "LICENSE": {
        "size": 11343, "sha256": "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e"}}
    if spec.get("files") != expected_files:
        raise ValueError("14B Builder official artifacts differ")
    return spec


def verify() -> dict[str, Any]:
    spec = manifest()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise ValueError("locked 14B Builder requires Darwin arm64")
    directory = root()
    for name, record in spec["files"].items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(directory):
            raise ValueError("14B Builder artifact unavailable")
        if path.stat().st_size != record["size"]:
            raise ValueError("14B Builder artifact size differs")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                raise ValueError("14B Builder artifact hash differs")
    if {"engine/" + p.name for p in (directory / "engine").iterdir() if p.is_file()} != {
            name for name in spec["files"] if name.startswith("engine/")}:
        raise ValueError("unlocked 14B Builder engine library")
    return spec
