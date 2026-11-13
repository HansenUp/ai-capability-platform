"""Private managed-Run failure metadata, bound to stored owner and RunInput.

Trusted API opt-in only; no model request, prompt, output, credential or exception
text. A failure to observe must never alter execution or its original rejection.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import os
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import HTTPException

from runtime.execution import builder_local_diagnostics as local

STAGES = frozenset(
    {
        "execution_model_verify",
        "harness_open_binding",
        "harness_binding",
        "harness_authorization",
        "harness_observations",
        "harness_build_input",
        "harness_native",
        "harness_post_binding",
        "harness_post_authorization",
        "harness_response",
        "harness_tool_call",
        "harness_terminal",
    }
)
_BEFORE_NATIVE = frozenset(
    {
        "execution_model_verify",
        "harness_open_binding",
        "harness_binding",
        "harness_authorization",
        "harness_observations",
        "harness_build_input",
    }
)
_run = contextvars.ContextVar("builder_owned_run_failure_scope", default=None)
_stage = contextvars.ContextVar("builder_owned_run_failure_stage", default=None)
_seen = contextvars.ContextVar("builder_owned_run_recorded_exceptions", default=None)


@asynccontextmanager
async def owned_run_scope(run_id: str, *, subject: str, tenant_id: str):
    """API calls inside verified_request_scope, after persisted private admission.

    Reloads the actual Run/RunInput/created event/canonical Agent using the same
    original bridge verifier. Caller-supplied snapshots cannot establish a scope.
    No authorization is granted; unobservable scope simply records nothing.
    """
    binding = None
    current = local._scope.get()
    if current is not None and current.subject == subject and current.tenant_id == tenant_id:
        try:
            if local._directory() is not None:
                from runtime.execution import builder_managed_bridge as bridge
                from runtime.execution import builder_managed_definition as definition
                from runtime.execution import builder_managed_profiles as profiles

                stored = await bridge.load_binding(run_id, subject=subject, tenant=tenant_id, allow_submitted=True)
                binding = {
                    "run_id": stored["run_id"],
                    "agent_version": stored["agent_version"],
                    "definition_digest": stored["definition_digest"],
                    "planning_policy": profiles.by_version(stored["agent_version"]).policy,
                    "original_plan_input_digest": hashlib.sha256(definition.canonical(stored["plan_input"])).hexdigest(),
                    "scope_id": current.scope_id,
                    "tenant_id": tenant_id,
                    "subject": subject,
                }
        except Exception:
            # Observation is best effort; cancellation is BaseException and still propagates.
            binding = None
    token = _run.set(binding)
    phase = _stage.set(None)
    seen = _seen.set([])
    try:
        yield
    except Exception as exc:
        # Preserve uncaught HTTPException/DB failures exactly; cancellation is
        # BaseException and deliberately not classified as a failure.
        capture(run_id, exc)
        raise
    finally:
        _seen.reset(seen)
        _stage.reset(phase)
        _run.reset(token)


def checkpoint(run_id: str, stage: str):
    binding = _run.get()
    if binding is not None and binding["run_id"] == run_id and stage in STAGES:
        _stage.set(stage)


def error_kind(error: BaseException):
    if isinstance(error, asyncio.CancelledError):
        return None
    code = getattr(error, "code", None)
    if type(code) is str and code == "RAG_GENERATIVE_CANCELLED":
        return None
    if type(code) is str and code == "RAG_GENERATIVE_TIMEOUT":
        return "native_timeout"
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(error, HTTPException):
        return {401: "authentication_rejected", 403: "authorization_rejected", 404: "source_unavailable", 409: "source_changed"}.get(
            error.status_code, "http_rejected"
        )
    if isinstance(error, httpx.HTTPError):
        return "transport_error"
    if isinstance(error, json.JSONDecodeError):
        return "json_decode_error"
    if isinstance(error, OSError):
        return "os_error"
    if isinstance(error, KeyError):
        return "missing_field"
    if isinstance(error, TypeError):
        return "type_error"
    if isinstance(error, ValueError):
        return "contract_error"
    return "other"


def capture(run_id: str, error: BaseException, *, stage: str | None = None):
    """Only fixed stage/kind and server-owned hashes; never str(error)."""
    try:
        binding = _run.get()
        scope = local._scope.get()
        actual_stage = stage or _stage.get()
        kind = error_kind(error)
        if (
            binding is None
            or scope is None
            or binding["run_id"] != run_id
            or actual_stage not in STAGES
            or kind is None
            or binding["subject"] != scope.subject
            or binding["tenant_id"] != scope.tenant_id
            or binding["scope_id"] != scope.scope_id
        ):
            return None
        with local._CAPTURE_LOCK:
            recorded = _seen.get()
            if recorded is None or any(item is error for item in recorded):
                return None
            directory = local._directory()
            if directory is None:
                return None
            record = {
                "protocol": "builder-local-owned-run-failure-v1",
                "created_at": time.time(),
                **binding,
                "failure_stage": actual_stage,
                "error_kind": kind,
                "native_output_recorded": False,
                "native_output_availability": "not_requested_at_stage" if actual_stage in _BEFORE_NATIVE else "not_collected",
                "local_only": True,
                "confirmable": False,
                "executes_actions": False,
            }
            encoded = local._redact(json.dumps(record, ensure_ascii=False, allow_nan=False), scope).encode()
            if len(encoded) > local.MAX_RECORD_BYTES:
                return None
            local._prune(directory, incoming=len(encoded))
            name = local.PREFIX + uuid.uuid4().hex + ".json"
            fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
            # Keep the original object only for this owned scope. Do not hash,
            # serialize or globally cache exceptions/tracebacks. Failed writes
            # remain retryable by the enclosing safety observer.
            recorded.append(error)
            return name
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, UnicodeError):
        return None


def capture_current(error: BaseException, *, stage: str):
    binding = _run.get()
    return capture(binding["run_id"], error, stage=stage) if binding is not None else None
