"""Opt-in local early inference failures with explicitly absent native output.

No prompt/body/exception text or output placeholder is persisted. Reuses the
existing verified scope, dev-only owner directory, TTL and capacity controls.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import time
import uuid

from runtime.execution import builder_local_diagnostics as local

STAGES = frozenset(
    {"model_verify", "prompt_projection", "snapshot", "tokenization", "tokenizer_parse", "preflight", "native_command", "native_run"}
)
HASH_KEYS = (
    "input_digest",
    "original_plan_input_digest",
    "model_manifest_digest",
    "prompt_sha256",
    "schema_sha256",
    "sampling_schema_sha256",
    "validation_schema_sha256",
)
_state = contextvars.ContextVar("builder_early_failure_stage", default=None)


def checkpoint(stage: str, evidence: dict):
    state = _state.get()
    if state is not None:
        state["stage"] = stage
        state["evidence"] = {key: evidence[key] for key in HASH_KEYS if key in evidence}


def _kind(exc):
    code = getattr(exc, "code", None)
    if type(code) is str and code == "RAG_GENERATIVE_TIMEOUT":
        return "inference_timeout"
    if type(code) is str and code == "RAG_GENERATIVE_CANCELLED":
        return "inference_cancelled"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, json.JSONDecodeError):
        return "json_decode_error"
    if isinstance(exc, OSError):
        return "os_error"
    if isinstance(exc, ValueError):
        return "value_error"
    if isinstance(exc, TypeError):
        return "type_error"
    return "other"


def capture_early_failure(*, stage: str, evidence: dict, error: Exception) -> str | None:
    """Best effort metadata only; no empty-string SHA pretending to be output."""
    try:
        scope = local._scope.get()
        if scope is None or stage not in STAGES:
            return None
        with local._CAPTURE_LOCK:
            directory = local._directory()
            if directory is None:
                return None
            record = {
                "protocol": "builder-local-early-inference-failure-v1",
                "created_at": time.time(),
                "local_only": True,
                "confirmable": False,
                "executes_actions": False,
                "scope_id": scope.scope_id,
                "tenant_id": scope.tenant_id,
                "subject": scope.subject,
                "failure_stage": stage,
                "error_kind": _kind(error),
                "reason_code": "EARLY_INFERENCE_FAILED",
                "native_output_available": False,
            }
            for key in HASH_KEYS:
                value = evidence.get(key)
                if type(value) is str and re.fullmatch("[a-f0-9]{64}", value):
                    record[key] = value
            encoded = json.dumps(record, ensure_ascii=False, allow_nan=False).encode()
            # Same final credential redaction as existing local capture.
            encoded = local._redact(encoded.decode(), scope).encode()
            if len(encoded) > local.MAX_RECORD_BYTES:
                return None
            local._prune(directory, incoming=len(encoded))
            name = local.PREFIX + uuid.uuid4().hex + ".json"
            fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(encoded)
            return name
    except (OSError, ValueError, TypeError, RuntimeError, UnicodeError):
        return None


@contextlib.contextmanager
def early_failure_scope():
    state = {"stage": "model_verify", "evidence": {}}
    token = _state.set(state)
    try:
        yield
    except Exception as exc:
        capture_early_failure(stage=state["stage"], evidence=state["evidence"], error=exc)
        raise
    finally:
        _state.reset(token)
