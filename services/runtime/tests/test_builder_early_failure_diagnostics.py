"""Actual exception injection into installed V18; no native execution or tokenizer."""

import contextlib
import json
import stat
from types import SimpleNamespace

import pytest
from test_builder_local_diagnostics import configured as configured
from test_builder_local_diagnostics import scope
from test_builder_tool_decision_v16 import read
from test_builder_tool_decision_v18 import build

from runtime.execution import builder_early_failure_diagnostics as early
from runtime.execution import builder_model14
from runtime.rag import generative_model as engine


def staged():
    from runtime.execution import builder_tool_decision_v18
    return builder_tool_decision_v18


@pytest.mark.parametrize(
    "phase", ["model_verify", "prompt_projection", "snapshot", "tokenization", "tokenizer_parse", "preflight", "native_run"]
)
def test_actual_staged_inference_exception_records_absent_output(configured, monkeypatch, phase):
    v = staged()
    body = v.ToolDecisionInput.model_validate(build([read()]).model_dump(mode="json"))
    monkeypatch.setenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY", v.POLICY)
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", builder_model14.MODEL)
    evidence = {
        "manifest_digest": "b" * 64,
        "model_id": "synthetic",
        "parameters": {"max_output_tokens": 512, "context_tokens": 4096, "threads": 4, "timeout_seconds": 180},
        "tokenizer_executable": "engine/tokenize",
        "weight": "weight.gguf",
        "executable": "engine/cli",
    }
    secret = "never store body, prompt, path or private exception text"  # noqa: S105 - synthetic error-message sentinel.
    injected = TimeoutError(secret) if phase == "native_run" else ValueError(secret)

    def fail(*args, **kwargs):
        raise injected

    monkeypatch.setattr(builder_model14, "verify", fail if phase == "model_verify" else lambda: evidence)
    monkeypatch.setattr(builder_model14, "root", lambda: configured.parent)
    if phase == "prompt_projection":
        monkeypatch.setattr(v, "prompt_view", fail)
    monkeypatch.setattr(engine, "_inference_slot", contextlib.nullcontext)
    monkeypatch.setattr(engine, "_snapshot", fail if phase == "snapshot" else lambda *a: None)
    calls = []

    def command(args, env):
        calls.append(args)
        if phase == "tokenization" or (phase == "native_run" and len(calls) == 2):
            raise injected
        text = "invalid JSON" if phase == "tokenizer_parse" else json.dumps([1] * 3584 if phase == "preflight" else [1, 2])
        return SimpleNamespace(returncode=0, stdout=text, stderr="")

    monkeypatch.setattr(engine, "_run", command)
    with scope(), pytest.raises((ValueError, TimeoutError)):
        v.infer_once(body)
    records = list(configured.glob("builder-failure-*.json"))
    assert len(records) == 1
    record = json.loads(records[0].read_text())
    assert record["failure_stage"] == phase and record["native_output_available"] is False
    assert record["input_digest"] == v.digest(body.model_dump(mode="json"))
    assert record["original_plan_input_digest"] == v.digest(body.plan_input.model_dump(mode="json"))
    assert not set(record) & {"raw_output_sha256", "captured_native_sha256", "native_untrusted_text", "headers", "token", "prompt", "body"}
    assert secret not in records[0].read_text() and stat.S_IMODE(records[0].stat().st_mode) == 0o600
    if phase in {"snapshot", "tokenization", "tokenizer_parse", "preflight", "native_run"}:
        assert all(
            len(record[k]) == 64 for k in ["model_manifest_digest", "prompt_sha256", "sampling_schema_sha256", "validation_schema_sha256"]
        )
    assert len(calls) <= 2


def test_disabled_or_unverified_and_unknown_stage_never_record(configured, monkeypatch):
    kwargs = {"stage": "preflight", "evidence": {"input_digest": "a" * 64}, "error": ValueError("secret")}
    assert early.capture_early_failure(**kwargs) is None
    with scope():
        monkeypatch.delenv("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS")
        assert early.capture_early_failure(**kwargs) is None
        monkeypatch.setenv("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS", "1")
        assert early.capture_early_failure(**(kwargs | {"stage": "native_returned"})) is None
    assert not configured.exists()


def test_record_failure_cannot_change_original_exception(configured, monkeypatch):
    exc = ValueError("private exception text")
    monkeypatch.setattr(early.local, "_directory", lambda: (_ for _ in ()).throw(OSError("private path")))
    with scope(), pytest.raises(ValueError) as got:
        with early.early_failure_scope():
            early.checkpoint("native_run", {"input_digest": "a" * 64, "prompt": "secret"})
            raise exc
    assert got.value is exc


def test_after_native_return_no_false_absent_output_record(configured):
    with scope(), pytest.raises(ValueError):
        with early.early_failure_scope():
            early.checkpoint("native_returned", {})
            raise ValueError("original raw capture branch owns this failure")
    assert not configured.exists()


@pytest.mark.parametrize(
    "code,kind", [("RAG_GENERATIVE_TIMEOUT", "inference_timeout"), ("RAG_GENERATIVE_CANCELLED", "inference_cancelled")]
)
def test_known_engine_codes_are_fixed_not_exception_messages(configured, code, kind):
    with scope():
        name = early.capture_early_failure(
            stage="native_run", evidence={}, error=engine.GenerativeModelError(code, "private path and provider text")
        )
    value = json.loads((configured / name).read_text())
    assert value["error_kind"] == kind and "private path" not in (configured / name).read_text()


def test_capacity_ttl_and_production_disable(configured, monkeypatch):
    import os
    import time

    kwargs = {"stage": "preflight", "evidence": {}, "error": ValueError("private")}
    with scope():
        for _ in range(18):
            assert early.capture_early_failure(**kwargs)
        assert len(list(configured.glob("builder-failure-*.json"))) == 16
        for p in configured.glob("builder-failure-*.json"):
            os.utime(p, (time.time() - 90000,) * 2)
        assert early.capture_early_failure(**kwargs)
        assert len(list(configured.glob("builder-failure-*.json"))) == 1
        monkeypatch.setenv("RUNTIME_ENV", "prod")
        assert early.capture_early_failure(**kwargs) is None
