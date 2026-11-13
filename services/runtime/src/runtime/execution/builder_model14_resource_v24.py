"""Explicit phase-bounded resource policy over the unchanged official 14B assets."""

from __future__ import annotations

import hashlib
import json
import math
import platform
import time
from contextlib import contextmanager
from copy import deepcopy

from runtime.execution import builder_model14 as origin
from runtime.execution.builder_model import source_root
from runtime.rag import generative_model as engine

_now = time.monotonic
MODEL = origin.MODEL
POLICY = "builder14b-capacity6144-v24"
RESOURCE_BUDGET_VERSION = "builder14b-capacity6144-budget-v2"
BUDGET = {
    "version": RESOURCE_BUDGET_VERSION,
    "context_tokens": 6144,
    "output_tokens": 512,
    "threads": 4,
    "setup_seconds": 60,
    "native_seconds": 300,
    "request_seconds": 360,
    "run_wall_seconds": 1800,
    "max_native_calls": 8,
    "remaining_wall_clamp": True,
}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def resource_contract():
    return deepcopy(BUDGET)


def resource_contract_digest():
    return resource_budget_digest()


def resource_budget_digest():
    return hashlib.sha256(canonical(BUDGET)).hexdigest()


def root():
    return origin.root()


def manifest():
    old = origin.manifest()
    expected = {k: v for k, v in old.items() if k != "manifest_digest"}
    expected.update(
        protocol="builder-planner-resource-gguf-v3",
        origin_manifest_digest=old["manifest_digest"],
        resource_policy=POLICY,
        execution_budget=BUDGET,
        parameters={**old["parameters"], "timeout_seconds": 360, "context_tokens": 6144},
    )
    expected["manifest_digest"] = hashlib.sha256(canonical(expected)).hexdigest()
    value = json.loads((source_root() / "docs/models/builder-planner-qwen14b-v24.json").read_text())
    if value != expected:
        raise ValueError("Explicit Builder resource manifest differs")
    return value


_CURRENT_CANCEL = object()


def check_deadline(deadline, *, cancel=_CURRENT_CANCEL):
    if cancel is _CURRENT_CANCEL:
        cancel = getattr(engine._thread_state, "cancel", None)
    if cancel is not None and cancel.is_set():
        raise engine.GenerativeModelError("RAG_GENERATIVE_CANCELLED", "Builder resource cancelled")
    if _now() >= deadline:
        raise engine.GenerativeModelError("RAG_GENERATIVE_TIMEOUT", "Builder resource phase deadline exceeded")


class PhaseBudget:
    def __init__(self, started, remaining_seconds):
        if type(started) not in (int, float) or not math.isfinite(started):
            raise ValueError("Managed start time invalid")
        if type(remaining_seconds) is not int or remaining_seconds < 1 or remaining_seconds > 1800:
            raise ValueError("Managed remaining wall invalid")
        self.phase = "model_verify"
        self.safe_evidence = {}
        self.started = started
        self.request_deadline = started + min(BUDGET["request_seconds"], remaining_seconds)
        self.setup_deadline = min(self.request_deadline, started + BUDGET["setup_seconds"])
        self.native_started = None
        self.native_deadline = None

    def begin_native(self):
        check_deadline(self.setup_deadline)
        now = _now()
        self.native_started = now
        self.native_deadline = min(self.request_deadline, now + BUDGET["native_seconds"])
        engine._thread_state.deadline = self.native_deadline
        return self.native_deadline

    def evidence(self):
        now = _now()
        return {
            "resource_budget_version": RESOURCE_BUDGET_VERSION,
            "resource_budget_digest": resource_budget_digest(),
            "setup_budget_seconds": round(self.setup_deadline - self.started, 6),
            "native_budget_seconds": round(self.native_deadline - self.native_started, 6) if self.native_started is not None else None,
            "request_budget_seconds": round(self.request_deadline - self.started, 6),
            "setup_elapsed_seconds": round((self.native_started if self.native_started is not None else now) - self.started, 6),
            "native_elapsed_seconds": round(now - self.native_started, 6) if self.native_started is not None else None,
        }


@contextmanager
def inference_slot(deadline):
    previous = getattr(engine._thread_state, "deadline", None)
    acquired = False
    try:
        check_deadline(deadline)
        while not engine._mutex.acquire(timeout=0.1):
            check_deadline(deadline)
        acquired = True
        engine._thread_state.deadline = deadline
        check_deadline(deadline)
        yield
    finally:
        engine._thread_state.deadline = previous
        if acquired:
            engine._mutex.release()


def verify(*, deadline=None, cancel=None):
    """Full bytes every time; same source assets, no alternate weights or cache."""
    deadline = min(deadline if deadline is not None else float("inf"), _now() + 60)
    check_deadline(deadline, cancel=cancel)
    spec = manifest()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise ValueError("Locked Builder resource platform differs")
    directory = root()
    for name, record in spec["files"].items():
        check_deadline(deadline, cancel=cancel)
        path = directory / name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(directory):
            raise ValueError("Builder resource asset unavailable")
        before = path.stat()
        if before.st_size != record["size"]:
            raise ValueError("Builder resource asset size differs")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while True:
                check_deadline(deadline, cancel=cancel)
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        after = path.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ) or digest.hexdigest() != record["sha256"]:
            raise ValueError("Builder resource asset bytes changed")
    if {"engine/" + p.name for p in (directory / "engine").iterdir() if p.is_file()} != {
        k for k in spec["files"] if k.startswith("engine/")
    }:
        raise ValueError("Builder resource engine inventory differs")
    check_deadline(deadline, cancel=cancel)
    return spec


def snapshot(directory, destination, spec, deadline):
    """Private copy with full readback SHA; cancellation/deadline between chunks."""
    for name, record in spec["files"].items():
        check_deadline(deadline)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with (directory / name).open("rb") as source, target.open("wb") as output:
            while True:
                check_deadline(deadline)
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
        digest = hashlib.sha256()
        with target.open("rb") as source:
            while True:
                check_deadline(deadline)
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        if target.stat().st_size != record["size"] or digest.hexdigest() != record["sha256"]:
            raise ValueError("Builder resource snapshot bytes differ")
        target.chmod(0o500 if name.startswith("engine/") else 0o400)
