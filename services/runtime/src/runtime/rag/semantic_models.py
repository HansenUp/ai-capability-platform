"""Offline locked multilingual NLI; scores estimate entailment, never truth certainty.

No download, remote code, pickle, truncation or lexical fallback belongs here.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from runtime.quality.common import digest


class SemanticModelError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _source_root() -> Path:
    return Path(__file__).resolve().parents[5]


def _root() -> Path:
    return Path(os.environ.get("RUNTIME_RAG_SEMANTIC_ROOT", str(_source_root() / ".local/rag-models/semantic"))).resolve()


def public_manifest() -> dict[str, Any]:
    try:
        spec = json.loads((_source_root() / "docs/models/rag-semantic-model.json").read_text())
        if not isinstance(spec, dict) or spec["protocol"] != "local-semantic-nli-onnx-lock-v1":
            raise ValueError("invalid semantic lock")
        if not re.fullmatch(r"[0-9a-f]{40}", spec["revision"]) or spec["model_id"] != "MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli":
            raise ValueError("invalid immutable semantic model identity")
        if digest({k: v for k, v in spec.items() if k != "manifest_digest"}) != spec["manifest_digest"]:
            raise ValueError("semantic manifest digest mismatch")
        if spec["source"] != "https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli" or spec["license"] != "mit":
            raise ValueError("semantic model source invalid")
        if spec["parameters"] != {
            "max_pair_tokens": 512, "truncation": False, "threads": 1, "microbatch_size": 1, "score_decimals": 8,
            "providers": ["CPUExecutionProvider"],
            "labels": ["entailment", "neutral", "contradiction"],
            "output": "softmax-probabilities-not-calibrated-certainty", "input_order": ["premise", "hypothesis"],
        }:
            raise ValueError("unsupported semantic model parameters")
        if spec["parameters"]["truncation"] is not False or any(
            type(spec["parameters"][key]) is not int for key in ("max_pair_tokens", "threads", "microbatch_size", "score_decimals")
        ):
            raise ValueError("invalid semantic parameter types")
        if not isinstance(spec["files"], dict) or set(spec["files"]) != {"model.onnx", "tokenizer.json", "config.json", "README.md"}:
            raise ValueError("semantic artifact inventory invalid")
        for key in ("runtime_version", "tokenizers_version", "numpy_version"):
            if not isinstance(spec[key], str) or not spec[key]:
                raise ValueError("missing dependency lock")
        sources = {"model.onnx": "onnx/model.onnx", "tokenizer.json": "onnx/tokenizer.json",
                   "config.json": "onnx/config.json", "README.md": "README.md"}
        for name, record in spec["files"].items():
            if record["source_file"] != sources[name]:
                raise ValueError("invalid semantic source artifact")
            if type(record["size"]) is not int or record["size"] < 1 or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"]):
                raise ValueError("invalid semantic artifact binding")
        return spec
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise SemanticModelError("RAG_SEMANTIC_MODEL_UNAVAILABLE", "local semantic model lock unavailable or invalid") from exc


def _verified(expected_digest: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    spec = public_manifest()
    if expected_digest != spec["manifest_digest"]:
        raise SemanticModelError("RAG_SEMANTIC_MODEL_INVALID", "bound semantic model changed")
    try:
        for package, key in [("onnxruntime", "runtime_version"), ("tokenizers", "tokenizers_version"), ("numpy", "numpy_version")]:
            if importlib.metadata.version(package) != spec[key]:
                raise SemanticModelError("RAG_SEMANTIC_MODEL_INVALID", "semantic inference dependency changed")
        data = {}
        for name, record in spec["files"].items():
            path = _root() / name
            if path.is_symlink() or not path.resolve().is_relative_to(_root()) or not path.is_file():
                raise SemanticModelError("RAG_SEMANTIC_MODEL_UNAVAILABLE", "semantic model files unavailable")
            if path.stat().st_size != record["size"]:
                raise SemanticModelError("RAG_SEMANTIC_MODEL_INVALID", "semantic artifact size mismatch")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != record["sha256"]:
                raise SemanticModelError("RAG_SEMANTIC_MODEL_INVALID", "semantic artifact digest mismatch")
            data[name] = raw
        config = json.loads(data["config.json"])
        if config.get("id2label") != {"0": "entailment", "1": "neutral", "2": "contradiction"}:
            raise SemanticModelError("RAG_SEMANTIC_MODEL_INVALID", "semantic classifier label order changed")
        return spec, data
    except (OSError, importlib.metadata.PackageNotFoundError, TypeError, ValueError) as exc:
        if isinstance(exc, SemanticModelError):
            raise
        raise SemanticModelError("RAG_SEMANTIC_MODEL_UNAVAILABLE", "semantic model artifacts or dependencies unavailable") from exc


def verify_model(expected_digest: str) -> dict[str, Any]:
    spec, _ = _verified(expected_digest)
    return spec


def model_catalog() -> dict[str, Any]:
    spec = public_manifest()
    try:
        verify_model(spec["manifest_digest"])
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except (SemanticModelError, ImportError):
        return {**spec, "available": False}
    return {**spec, "available": True}


_sessions: dict[tuple[str, str], tuple[Any, Any]] = {}
_mutex = threading.RLock()


def _session(spec: dict[str, Any], data: dict[str, bytes]) -> tuple[Any, Any]:
    key = (str(_root()), spec["manifest_digest"])
    with _mutex:
        if key not in _sessions:
            try:
                import onnxruntime as ort
                from tokenizers import Tokenizer

                ort.disable_telemetry_events()
                options = ort.SessionOptions()
                options.intra_op_num_threads = 1
                options.inter_op_num_threads = 1
                session = ort.InferenceSession(data["model.onnx"], options, providers=["CPUExecutionProvider"])
                tokenizer = Tokenizer.from_str(data["tokenizer.json"].decode("utf-8"))
                tokenizer.no_truncation()
                tokenizer.no_padding()
                _sessions[key] = (session, tokenizer)
            except Exception as exc:
                raise SemanticModelError("RAG_SEMANTIC_MODEL_UNAVAILABLE", "semantic CPU inference unavailable") from exc
        return _sessions[key]


_scores: dict[tuple[str, str, str, str], dict[str, float]] = {}


def infer_many(pairs: list[tuple[str, str]], expected_digest: str) -> list[dict[str, float]]:
    """Verify once for a bounded batch, fixed-row actual NLI, then reverify.

    Cache hits still undergo both current artifact checks. Never uses mtime/stat
    as proof of integrity. Full input pairs are tokenized before padding, never truncated.
    """
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= 64:
        raise SemanticModelError("RAG_SEMANTIC_INPUT_INVALID", "NLI batch must contain 1..64 pairs")
    for pair in pairs:
        if not isinstance(pair, tuple) or len(pair) != 2 or any(
            not isinstance(text, str) or not text.strip() or len(text) > 4000 for text in pair
        ):
            raise SemanticModelError("RAG_SEMANTIC_INPUT_INVALID", "bounded nonempty premise and hypothesis required")
    spec, data = _verified(expected_digest)
    root = str(_root())
    session, tokenizer = _session(spec, data)
    try:
        import numpy as np

        with _mutex:
            pending = list(dict.fromkeys(pair for pair in pairs if (root, expected_digest, *pair) not in _scores))
            if len(_scores) + len(pending) > 512:
                _scores.clear()
                pending = list(dict.fromkeys(pairs))
            encoded = [(pair, tokenizer.encode(*pair, add_special_tokens=True)) for pair in pending]
            if any(len(tokens.ids) > spec["parameters"]["max_pair_tokens"] for _, tokens in encoded):
                raise SemanticModelError("RAG_SEMANTIC_CONTEXT_EXCEEDED", "full NLI pair exceeds 512 tokens; not truncated")
            names = {item.name for item in session.get_inputs()}
            if not names.issubset({"input_ids", "attention_mask"}) or "input_ids" not in names:
                raise SemanticModelError("RAG_SEMANTIC_MODEL_INVALID", "unsupported NLI model inputs")
            for start in range(0, len(encoded)):
                group = encoded[start:start + 1]
                width = max(len(tokens.ids) for _, tokens in group)
                ids = np.full((len(group), width), 1, dtype=np.int64)
                mask = np.zeros((len(group), width), dtype=np.int64)
                for row, (_, tokens) in enumerate(group):
                    ids[row, :len(tokens.ids)] = tokens.ids
                    mask[row, :len(tokens.ids)] = tokens.attention_mask
                inputs = {"input_ids": ids, "attention_mask": mask}
                logits = np.asarray(session.run(None, {name: inputs[name] for name in names})[0], dtype=np.float64)
                if logits.shape != (len(group), 3) or not np.isfinite(logits).all():
                    raise SemanticModelError("RAG_SEMANTIC_OUTPUT_INVALID", "semantic classifier output invalid")
                probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
                probabilities /= probabilities.sum(axis=1, keepdims=True)
                for (pair, _), values in zip(group, probabilities, strict=True):
                    if len(_scores) >= 512:
                        _scores.pop(next(iter(_scores)))
                    _scores[root, expected_digest, *pair] = dict(zip(
                        ("entailment", "neutral", "contradiction"), (round(float(v), 8) for v in values), strict=True
                    ))
            result = [_scores[root, expected_digest, *pair].copy() for pair in pairs]
        if str(_root()) != root:
            raise SemanticModelError("RAG_SEMANTIC_MODEL_INVALID", "semantic model root changed")
        _verified(expected_digest)
        return result
    except SemanticModelError:
        raise
    except Exception as exc:
        raise SemanticModelError("RAG_SEMANTIC_INFERENCE_FAILED", "local NLI inference failed") from exc


def infer(premise: str, hypothesis: str, expected_digest: str) -> dict[str, float]:
    return infer_many([(premise, hypothesis)], expected_digest)[0]
