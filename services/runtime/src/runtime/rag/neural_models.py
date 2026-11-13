"""Offline pretrained ONNX encoders. Never downloads, executes remote code or falls back.

The checked-in lock binds every local artifact and inference policy. Synthetic
business text is processed only on CPU; model weights remain outside source archives.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from runtime.quality.common import digest


class NeuralModelError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _source_root() -> Path:
    return Path(__file__).resolve().parents[5]


def _lock() -> dict[str, Any]:
    try:
        value = json.loads((_source_root() / "docs/models/rag-neural-models.json").read_text())
        if not isinstance(value, dict) or value.get("protocol") != "local-pretrained-onnx-lock-v1":
            raise ValueError("invalid lock protocol")
        for kind in ("embedding", "reranker"):
            spec = value[kind]
            if not isinstance(spec, dict):
                raise ValueError("invalid model specification")
            for key in ("model_id", "revision", "manifest_digest", "runtime_version", "tokenizers_version", "numpy_version", "pad_token"):
                if not isinstance(spec[key], str) or not spec[key]:
                    raise ValueError("missing model specification")
            if not re.fullmatch(r"[0-9a-f]{40}", spec["revision"]) or not re.fullmatch(r"[0-9a-f]{64}", spec["manifest_digest"]):
                raise ValueError("invalid immutable model binding")
            if type(spec["max_length"]) is not int or not 1 <= spec["max_length"] <= 512 or type(spec["pad_token_id"]) is not int:
                raise ValueError("invalid tokenizer parameters")
            files = spec["files"]
            if not isinstance(files, dict) or not {"onnx/model_qint8_arm64.onnx", "tokenizer.json"}.issubset(files):
                raise ValueError("missing local model files")
            for name, record in files.items():
                path = Path(name)
                if path.is_absolute() or ".." in path.parts or "\\" in name or not isinstance(record, dict):
                    raise ValueError("invalid local model path")
                if type(record["size"]) is not int or record["size"] < 1 or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"]):
                    raise ValueError("invalid model file binding")
            if digest({k: v for k, v in spec.items() if k != "manifest_digest"}) != spec["manifest_digest"]:
                raise ValueError("model manifest integrity mismatch")
        if type(value["embedding"]["dimensions"]) is not int or value["embedding"]["dimensions"] != 384:
            raise ValueError("invalid embedding dimensions")
        return value
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise NeuralModelError("RAG_NEURAL_MODELS_UNAVAILABLE", "local model lock unavailable or invalid") from exc


def _root() -> Path:
    return Path(os.environ.get("RUNTIME_RAG_MODEL_ROOT", str(_source_root() / ".local/rag-models"))).resolve()


def _verified(kind: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    spec = _lock()[kind]
    try:
        for package, key in [("onnxruntime", "runtime_version"), ("tokenizers", "tokenizers_version"), ("numpy", "numpy_version")]:
            if importlib.metadata.version(package) != spec[key]:
                raise NeuralModelError("RAG_NEURAL_MODELS_INVALID", "local inference dependency version changed")
    except importlib.metadata.PackageNotFoundError as exc:
        raise NeuralModelError("RAG_NEURAL_MODELS_UNAVAILABLE", "local inference dependencies unavailable") from exc
    metadata = {k: v for k, v in spec.items() if k != "manifest_digest"}
    if digest(metadata) != spec["manifest_digest"]:
        raise NeuralModelError("RAG_NEURAL_MODELS_INVALID", "model manifest integrity mismatch")
    data: dict[str, bytes] = {}
    try:
        for name, record in spec["files"].items():
            path = _root() / kind / name
            if not path.resolve().is_relative_to(_root()) or path.is_symlink() or not path.is_file():
                raise NeuralModelError("RAG_NEURAL_MODELS_UNAVAILABLE", "local pretrained model files unavailable")
            # Read these exact bytes once, before creating an ONNX session/tokenizer.
            if path.stat().st_size != record["size"]:
                raise NeuralModelError("RAG_NEURAL_MODELS_INVALID", "local model file size mismatch")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != record["sha256"]:
                raise NeuralModelError("RAG_NEURAL_MODELS_INVALID", "local model file digest mismatch")
            data[name] = raw
    except OSError as exc:
        raise NeuralModelError("RAG_NEURAL_MODELS_UNAVAILABLE", "local pretrained model files unavailable") from exc
    return spec, data


def model_catalog() -> dict[str, Any]:
    lock = _lock()
    result = {"embedding": lock["embedding"], "reranker": lock["reranker"]}
    try:
        _verified("embedding")
        _verified("reranker")
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except (NeuralModelError, ImportError):
        return {**result, "available": False}
    return {**result, "available": True}


def assert_model_digests(embedding_digest: str, reranker_digest: str) -> None:
    for kind, expected in [("embedding", embedding_digest), ("reranker", reranker_digest)]:
        spec, _ = _verified(kind)
        if spec["manifest_digest"] != expected:
            raise NeuralModelError("RAG_NEURAL_MODELS_INVALID", "bound pretrained model manifest changed")


_sessions: dict[tuple[str, str, str], tuple[Any, Any]] = {}
_mutex = threading.RLock()


def _session(kind: str) -> tuple[Any, Any, dict[str, Any]]:
    spec, data = _verified(kind)  # Integrity is checked even when inference is cached.
    key = (str(_root()), kind, spec["manifest_digest"])
    with _mutex:
        if key not in _sessions:
            try:
                import onnxruntime as ort
                from tokenizers import Tokenizer

                ort.disable_telemetry_events()
                options = ort.SessionOptions()
                options.intra_op_num_threads = 1
                options.inter_op_num_threads = 1
                options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                session = ort.InferenceSession(
                    data["onnx/model_qint8_arm64.onnx"], sess_options=options, providers=["CPUExecutionProvider"]
                )
                tokenizer = Tokenizer.from_str(data["tokenizer.json"].decode("utf-8"))
                tokenizer.enable_truncation(max_length=spec["max_length"], strategy="longest_first", direction="right")
                tokenizer.enable_padding(pad_id=spec["pad_token_id"], pad_token=spec["pad_token"])
                _sessions[key] = (session, tokenizer)
            except Exception as exc:
                raise NeuralModelError("RAG_NEURAL_INFERENCE_FAILED", "local pretrained model session unavailable") from exc
        return (*_sessions[key], spec)


def _texts(texts: list[str], limit: int) -> tuple[str, ...]:
    if (
        not isinstance(texts, list)
        or not 1 <= len(texts) <= limit
        or any(not isinstance(t, str) or not t.strip() or len(t) > 4000 for t in texts)
    ):
        raise NeuralModelError("RAG_NEURAL_INPUT_INVALID", "bounded nonempty local text required")
    return tuple(texts)


def _inputs(session: Any, tokenizer: Any, texts: tuple[str, ...], query: str | None = None) -> dict[str, Any]:
    import numpy as np

    encoded = tokenizer.encode_batch(list(texts) if query is None else [(query, t) for t in texts])
    candidates = {
        "input_ids": np.asarray([e.ids for e in encoded], dtype=np.int64),
        "attention_mask": np.asarray([e.attention_mask for e in encoded], dtype=np.int64),
        "token_type_ids": np.asarray([e.type_ids for e in encoded], dtype=np.int64),
    }
    return {item.name: candidates[item.name] for item in session.get_inputs()}


@lru_cache(maxsize=256)
def _embed_cached(root: str, manifest: str, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
    import numpy as np

    session, tokenizer, _ = _session("embedding")
    rows: list[tuple[float, ...]] = []
    with _mutex:
        for start in range(0, len(texts), 8):
            inputs = _inputs(session, tokenizer, texts[start : start + 8])
            output = session.run(None, inputs)[0]
            mask = inputs["attention_mask"][..., None]
            pooled = (output * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1)
            pooled /= np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
            if pooled.shape[1] != 384 or not np.isfinite(pooled).all():
                raise NeuralModelError("RAG_NEURAL_INFERENCE_FAILED", "invalid pretrained embedding output")
            rows.extend(tuple(round(float(v), 8) for v in row) for row in pooled)
    return tuple(rows)


def embed_texts(texts: list[str]) -> list[list[float]]:
    values = _texts(texts, 147)
    spec, _ = _verified("embedding")
    try:
        return [list(row) for row in _embed_cached(str(_root()), spec["manifest_digest"], values)]
    except NeuralModelError:
        raise
    except Exception as exc:
        raise NeuralModelError("RAG_NEURAL_INFERENCE_FAILED", "local pretrained embedding failed") from exc


@lru_cache(maxsize=256)
def _rerank_cached(root: str, manifest: str, query: str, texts: tuple[str, ...]) -> tuple[float, ...]:
    session, tokenizer, _ = _session("reranker")
    with _mutex:
        output = session.run(None, _inputs(session, tokenizer, texts, query))[0]
    scores = tuple(round(float(v), 8) for v in output.reshape(-1))
    if len(scores) != len(texts) or not all(math.isfinite(v) for v in scores):
        raise NeuralModelError("RAG_NEURAL_INFERENCE_FAILED", "invalid neural reranker output")
    return scores


def rerank_pairs(query: str, texts: list[str]) -> list[float]:
    values = _texts(texts, 8)
    _texts([query], 1)
    spec, _ = _verified("reranker")
    try:
        return list(_rerank_cached(str(_root()), spec["manifest_digest"], query, values))
    except NeuralModelError:
        raise
    except Exception as exc:
        raise NeuralModelError("RAG_NEURAL_INFERENCE_FAILED", "local pretrained reranking failed") from exc
