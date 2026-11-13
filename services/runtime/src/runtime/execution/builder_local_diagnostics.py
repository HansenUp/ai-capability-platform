"""Explicit local development failure evidence, never a public API response.

Only verified request scopes may opt in. No request body, prompt, headers or
credential values are persisted. Native text is untrusted data, never executed.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import re
import stat
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

MAX_NATIVE_BYTES = 16384
MAX_RECORD_BYTES = 32768
MAX_FILES = 16
MAX_TOTAL_BYTES = 1048576
TTL_SECONDS = 86400
PREFIX = "builder-failure-"
_HASH = re.compile(r"[a-f0-9]{64}")
_JWT = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])")
_BEARER = re.compile(r"(?i)bearer[ \t]+[^\s\"'<>]+")


@dataclass(frozen=True)
class VerifiedLocalScope:
    tenant_id: str
    subject: str
    scope_id: str
    credentials: tuple[str, ...] = field(default=(), repr=False)
    target_binding: tuple[str, str, str] | None = None


_scope = contextvars.ContextVar("builder_verified_local_diagnostic_scope", default=None)


@contextlib.contextmanager
def verified_request_scope(*, tenant_id: str, subject: str, scope_id: str, credentials=(), target_binding=None):
    """Trusted API only, after signature/human/tenant validation; not authorization."""
    if (type(tenant_id) is not str or not 1 <= len(tenant_id) <= 128
            or type(subject) is not str or not subject.startswith("human:") or len(subject) > 256
            or type(scope_id) is not str or _HASH.fullmatch(scope_id) is None
            or type(credentials) not in (tuple, list) or len(credentials) > 8
            or any(type(v) is not str or not v or len(v) > 16384 for v in credentials)):
        raise ValueError("verified local diagnostic scope invalid")
    if target_binding is not None and (
            type(target_binding) is not tuple or len(target_binding) != 3
            or type(target_binding[0]) is not str or re.fullmatch(r"run_[a-zA-Z0-9_-]{1,124}", target_binding[0]) is None
            or type(target_binding[1]) is not str or _HASH.fullmatch(target_binding[1]) is None
            or target_binding[2] not in {"bounded-cited-chat-json-v3", "bounded-cited-chat-json-14b-v4"}):
        raise ValueError("verified target diagnostic binding invalid")
    normalized = list(credentials)
    for value in credentials:
        if value.lower().startswith("bearer ") and value[7:]:
            normalized.append(value[7:])
    token = _scope.set(VerifiedLocalScope(tenant_id, subject, scope_id, tuple(normalized), target_binding))
    try:
        yield
    finally:
        _scope.reset(token)


def _redact(value, scope):
    text = value
    for credential in sorted(scope.credentials, key=len, reverse=True):
        text = text.replace(credential, "[CREDENTIAL_REDACTED]")
    text = _BEARER.sub("[BEARER_REDACTED]", text)
    return _JWT.sub("[JWT_REDACTED]", text)


def _directory():
    if (os.environ.get("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS") != "1"
            or os.environ.get("RUNTIME_ENV", "dev") != "dev"
            or os.environ.get("PLATFORM_ENV", "dev").lower() == "prod"):
        return None
    raw = os.environ.get("RUNTIME_BUILDER_DIAGNOSTIC_DIR")
    if not raw or not Path(raw).is_absolute():
        return None
    from runtime.config import settings
    if settings.runtime_env != "dev":
        return None
    directory = Path(raw)
    if any(p.is_symlink() for p in (directory, *directory.parents)):
        return None
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.stat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        return None
    return directory


def _prune(directory, *, incoming=0, now=None):
    now = time.time() if now is None else now
    candidates = []
    for p in directory.glob(PREFIX + "*.json"):
        info = p.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            continue
        if now - info.st_mtime >= TTL_SECONDS:
            p.unlink()
        else:
            candidates.append((info.st_mtime, p, info.st_size))
    candidates.sort(key=lambda v: (v[0], v[1].name))
    total = sum(v[2] for v in candidates)
    while candidates and (len(candidates) >= MAX_FILES or total + incoming > MAX_TOTAL_BYTES):
        _, p, size = candidates.pop(0)
        p.unlink()
        total -= size


def cleanup_local_failures():
    """Explicit operator cleanup plus automatic TTL/capacity cleanup on capture."""
    directory = _directory()
    if directory is not None:
        _prune(directory)


def _capture_failure(*, raw_native: str, inference_evidence: dict, failure_stage: str,
                    diagnostic: dict) -> str | None:
    """Best effort only: recording failure must never change proposal rejection.

    No arbitrary evidence/exception dictionaries are forwarded. Credentials are
    consumed only by redaction; originals/prompt/body are never stored.
    """
    try:
        scope = _scope.get()
        if scope is None:
            return None
        directory = _directory()
        if directory is None or type(raw_native) is not str:
            return None
        if failure_stage not in {"intent_parse", "intent_compile", "patch_compile", "output_schema", "capability_guard",
                                 "tool_decision_parse", "inference_failure"}:
            return None
        safe_native = _redact(raw_native, scope)
        native_bytes = safe_native.encode("utf-8")
        record = {"protocol":"builder-local-rejected-native-v1", "created_at":time.time(),
                  "local_only":True,"confirmable":False,"executes_actions":False,
                  "scope_id":scope.scope_id,"tenant_id":scope.tenant_id,"subject":scope.subject,
                  "failure_stage":failure_stage,"native_untrusted_text":native_bytes[:MAX_NATIVE_BYTES].decode("utf-8", errors="ignore"),
                  "native_redacted":safe_native != raw_native,"native_truncated":len(native_bytes) > MAX_NATIVE_BYTES,
                  "raw_output_sha256":hashlib.sha256(raw_native.encode("utf-8")).hexdigest()}
        if scope.target_binding is not None:
            record["target_run_id"], record["target_snapshot_digest"], record["generation_contract"] = scope.target_binding
        record["captured_native_sha256"] = hashlib.sha256(record["native_untrusted_text"].encode("utf-8")).hexdigest()
        for key in ("input_digest", "model_manifest_digest", "prompt_sha256", "schema_sha256"):
            value = inference_evidence.get(key)
            if type(value) is str and _HASH.fullmatch(value):
                record[key] = value
        from runtime.execution.builder_failure import POLICIES, SELECTIONS
        if inference_evidence.get("planning_policy") in POLICIES:
            record["planning_policy"] = inference_evidence["planning_policy"]
        if inference_evidence.get("model_selection") in SELECTIONS:
            record["model_selection"] = inference_evidence["model_selection"]
        for key in ("input_tokens", "output_tokens"):
            value = inference_evidence.get(key)
            if type(value) is int and 0 <= value <= 1000000:
                record[key] = value
        if type(diagnostic) is dict:
            reason = diagnostic.get("reason_code")
            kind = diagnostic.get("exception_kind")
            if type(reason) is str and re.fullmatch(r"[A-Z_]{1,64}", reason):
                record["reason_code"] = reason
            if kind in {"validation_error", "json_decode_error", "value_error", "other"}:
                record["exception_kind"] = kind
            sites = diagnostic.get("sites")
            if type(sites) is list:
                record["sites"] = [v for v in sites[:10] if type(v) is dict
                    and set(v) == {"module", "function", "line"}
                    and type(v["module"]) is str and v["module"].startswith("runtime.execution.")
                    and re.fullmatch(r"[A-Za-z0-9_.]{1,128}", v["module"])
                    and type(v["function"]) is str and re.fullmatch(r"[A-Za-z0-9_]{1,128}", v["function"])
                    and type(v["line"]) is int and 0 < v["line"] < 1000000]
            errors = diagnostic.get("validation_errors")
            if type(errors) is list:
                record["validation_errors"] = []
                for error in errors[:10]:
                    if (type(error) is dict and set(error) == {"type", "location"}
                            and type(error["type"]) is str and re.fullmatch(r"[A-Za-z0-9_]{1,64}", error["type"])
                            and type(error["location"]) is list and len(error["location"]) <= 12
                            and all(type(v) is int or type(v) is str and re.fullmatch(r"[A-Za-z0-9_.<>]{1,128}", v)
                                    for v in error["location"])):
                        record["validation_errors"].append(error)
        encoded = json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
        # Redact across all serialized fields as a last credential safety pass.
        encoded = _redact(encoded.decode("utf-8"), scope).encode("utf-8")
        if len(encoded) > MAX_RECORD_BYTES:
            return None
        _prune(directory, incoming=len(encoded))
        name = PREFIX + uuid.uuid4().hex + ".json"
        fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
        return name
    except (OSError, ValueError, TypeError, RuntimeError, UnicodeError):
        return None


_CAPTURE_LOCK = threading.Lock()

def capture_failure(*, raw_native: str, inference_evidence: dict, failure_stage: str, diagnostic: dict) -> str | None:
    with _CAPTURE_LOCK:
        return _capture_failure(raw_native=raw_native, inference_evidence=inference_evidence,
                                failure_stage=failure_stage, diagnostic=diagnostic)
