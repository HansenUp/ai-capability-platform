"""V23 private numeric over the unchanged V20 resource phase evidence, only from a verified stored owned Run."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import time
import uuid

from runtime.execution import builder_local_diagnostics as local
from runtime.execution import builder_run_failure_diagnostics as owned
from runtime.execution.builder_early_failure_diagnostics import _kind

HASHES = (
    "input_digest",
    "original_plan_input_digest",
    "model_manifest_digest",
    "planner_manifest_digest",
    "planner_resource_contract_digest",
    "prompt_sha256",
    "schema_sha256",
)
NUMBERS = (
    "setup_budget_seconds",
    "native_budget_seconds",
    "request_budget_seconds",
    "setup_elapsed_seconds",
    "native_elapsed_seconds",
    "preflight_input_tokens",
)
STAGES = {"model_verify", "snapshot", "tokenization", "preflight", "native_run"}


def observe(budget, evidence):
    for key in HASHES:
        value = evidence.get(key)
        if type(value) is str and re.fullmatch("[a-f0-9]{64}", value):
            budget.safe_evidence[key] = value
    value = evidence.get("preflight_input_tokens")
    if type(value) is int and 0 <= value <= 1000000:
        budget.safe_evidence["preflight_input_tokens"] = value


def capture(budget, error):
    try:
        binding = owned._run.get()
        scope = local._scope.get()
        if (
            isinstance(error, asyncio.CancelledError)
            or binding is None
            or binding.get("planning_policy") != "builder-managed-tool-decision-v23"
            or scope is None
            or budget.phase not in STAGES
            or _kind(error) == "inference_cancelled"
            or binding["subject"] != scope.subject
            or binding["tenant_id"] != scope.tenant_id
            or binding["scope_id"] != scope.scope_id
        ):
            return None
        with local._CAPTURE_LOCK:
            directory = local._directory()
            if directory is None:
                return None
            evidence = budget.evidence() | budget.safe_evidence
            record = {
                "protocol": "builder-local-resource-failure-v20",
                "created_at": time.time(),
                **binding,
                "phase": budget.phase,
                "error_kind": _kind(error),
                "native_output_available": False,
                "local_only": True,
                "confirmable": False,
                "executes_actions": False,
            }
            for key in HASHES:
                value = evidence.get(key)
                if type(value) is str and re.fullmatch("[a-f0-9]{64}", value):
                    record[key] = value
            for key in NUMBERS:
                value = evidence.get(key)
                if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1000000:
                    record[key] = value
            encoded = local._redact(json.dumps(record, ensure_ascii=False, allow_nan=False), scope).encode()
            if len(encoded) > local.MAX_RECORD_BYTES:
                return None
            local._prune(directory, incoming=len(encoded))
            name = local.PREFIX + uuid.uuid4().hex + ".json"
            fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
            return name
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, UnicodeError):
        return None
