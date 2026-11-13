"""Explicit source-count GBNF; synthetic backend protocol only, zero native."""

import asyncio
import json
import stat
import subprocess
import threading
from dataclasses import replace
from pathlib import Path
from typing import Literal

import pytest
from test_r2_rag_generation import result as old_result

from runtime.rag import generation as legacy
from runtime.rag import generation_v3 as generation
from runtime.rag import generative_model as engine
from runtime.rag import generative_model_v3 as backend
from runtime.rag.retrieval import GenerationConfig, RagConfig, RagError, digest


class GenerationV3(GenerationConfig):
    policy: Literal["bounded-cited-chat-json-v3"]


class ReferenceV3(RagConfig):
    generation: GenerationV3


def result(matched=True):
    value = old_result(matched=matched)
    payload = value.reference.model_dump(mode="json")
    payload["generation"]["policy"] = backend.POLICY
    return replace(value, reference=ReferenceV3.model_validate(payload))


def fake(answer, prompt, count=1):
    grammar = backend.sampling_grammar(count)
    return {
        **backend.parse_native_output(json.dumps({"answer": answer}, ensure_ascii=False), count),
        "generation_contract": backend.POLICY,
        "template_version": backend.TEMPLATE_VERSION,
        "model_manifest_digest": "e" * 64,
        "prompt_sha256": digest(prompt),
        "schema_sha256": digest(grammar),
        "sampling_schema_sha256": digest(grammar),
        "sampling_grammar_sha256": digest(grammar),
        "validation_schema_sha256": digest(backend.canonical(backend.validation_schema(count))),
        "sampling_format": "gbnf-v1",
        "sampling_adaptation_policy": backend.SAMPLING_ADAPTATION_POLICY,
        "citation_contract_sha256": digest(backend.canonical(backend.citation_contract(count))),
        "source_count": count,
        "allowed_citation_refs": list(range(1, count + 1)),
        "input_tokens": 80,
        "preflight_input_tokens": 80,
        "output_tokens": 30,
        "fresh_inference": True,
        "native_schema_sampling": True,
        "finish_reason": "eos",
        "termination_evidence": "cli-eog-stdout-v3",
    }


@pytest.mark.parametrize("count", [0, 4, True, None, 1.0])
def test_actual_source_count_mandatory_and_strict(count):
    with pytest.raises(engine.GenerativeModelError):
        backend.sampling_grammar(count)


@pytest.mark.parametrize(
    "raw",
    [
        '{"answer":"uncited"}',
        '{"answer":"fact[2]"}',
        '{"answer":"fact[0]"}',
        '{"answer":"fact[01]"}',
        '{"answer":"[1]"}',
        '{"answer":"fact[1] uncited"}',
        '{"answer":"fact[1]","answer":"duplicate[1]"}',
        '{"answer":"fact[1]"} user: extra',
        '{"answer":"fact\\u005b1\\u005d"}',
        '{"answer":"fact[1]","extra":null}',
        '{"answer":"' + "x" * 1601 + '[1]"}',
    ],
)
def test_strict_full_parser_rejects_no_citation_invalidmember_and_bad_json(raw):
    with pytest.raises(engine.GenerativeModelError):
        backend.parse_native_output(raw, 1)


@pytest.mark.parametrize(
    "answer",
    [
        "合成事实[1]。",
        'slash / and quote " plus backslash \\ end[1]',
        "line\nnext\tvalue[1]",
        "重复事实[1]。重复事实[1]。",
        "raw emoji 😀[1]",
        "literal \\u1234 text[1]",
    ],
)
def test_projection_preserves_exact_answer_escaping_and_repetition(answer):
    raw = json.dumps({"answer": answer}, ensure_ascii=False) + "\n[end of text]\n"
    value = backend.parse_native_output(raw, 1)
    assert value["text"] == answer and value["answer_sha256"] == digest(answer)
    assert value["raw_output_sha256"] == digest(raw) and value["postprocessing_repair"] is False


async def test_complete_uses_actual_source_count_and_provenance_no_repair(monkeypatch):
    value = result()
    query = "免费保修多久？"
    answer = "原样事实[1]。原样事实[1]。"
    seen = []
    monkeypatch.setattr(legacy, "validate_reference", lambda ref: {"manifest_digest": "e" * 64})

    async def generate(prompt, digest, *, source_count, source_binding_sha256):
        seen.append(source_count)
        return fake(answer, prompt, source_count) | {"source_binding_sha256": source_binding_sha256}

    monkeypatch.setattr(backend, "generate_async", generate)
    completed = await generation.complete(value, query)
    assert completed.answer == answer and seen == [len(value.citations)]
    proof = completed.pipeline["generation"]
    assert proof["source_count"] == 1 and proof["allowed_citation_refs"] == [1]
    assert proof["sampling_grammar_sha256"] == digest(backend.sampling_grammar(1))
    assert proof["source_binding_sha256"] == generation.source_binding(value)


@pytest.mark.parametrize(
    "key,value",
    [
        ("source_count", True),
        ("allowed_citation_refs", [True]),
        ("sampling_format", "json-schema"),
        ("sampling_grammar_sha256", "0" * 64),
        ("citation_contract_sha256", "0" * 64),
    ],
)
async def test_evidence_wrong_count_grammar_or_contract_fails(monkeypatch, key, value):
    retrieved = result()
    query = "免费保修多久？"
    monkeypatch.setattr(legacy, "validate_reference", lambda ref: {"manifest_digest": "e" * 64})

    async def generate(prompt, digest, *, source_count, source_binding_sha256):
        output = fake("事实[1]", prompt) | {"source_binding_sha256": source_binding_sha256}
        output[key] = value
        return output

    monkeypatch.setattr(backend, "generate_async", generate)
    with pytest.raises(RagError):
        await generation.complete(retrieved, query)


def test_actual_cli_uses_grammar_file_and_original_fixed_budget():
    command = backend.command_for(Path("/snapshot"), Path("/prompt"), Path("/grammar"), {"executable": "cli", "weight": "weight"})
    assert "--grammar-file" in command and "--json-schema-file" not in command
    assert command[command.index("-n") + 1] == "256" and command[command.index("-c") + 1] == "2048"
    assert command[command.index("-t") + 1] == "1" and "--no-conversation" in command


async def test_no_match_never_calls_native_and_does_not_create_citations(monkeypatch):
    monkeypatch.setattr(legacy, "validate_reference", lambda ref: {"manifest_digest": "e" * 64})

    async def forbidden(*a, **k):
        pytest.fail("no source must not sample")

    monkeypatch.setattr(backend, "generate_async", forbidden)
    completed = await generation.complete(result(False), "免费保修多久？")
    assert completed.pipeline["generation"]["status"] == "no_match"
    assert completed.pipeline["generation"]["citation_refs"] == []


def install_backend(monkeypatch, *, tokens=20, output_tokens=12, stdout='{"answer":"合成答案[1]"}\n[end of text]\n', stderr_eog=False):
    spec = {"executable": "engine/llama-completion", "weight": "weight.gguf", "tokenizer_executable": "engine/llama-tokenize"}
    monkeypatch.setattr(engine, "verify_model", lambda digest: spec)
    monkeypatch.setattr(engine, "_snapshot", lambda *a: None)
    calls = []

    def run(command, env):
        calls.append(command)
        if "--ids" in command:
            return subprocess.CompletedProcess(command, 0, json.dumps(list(range(tokens))), "")
        grammar = Path(command[command.index("--grammar-file") + 1]).read_text()
        assert grammar == backend.sampling_grammar(1)
        return subprocess.CompletedProcess(
            command,
            0,
            stdout,
            f"prompt eval time = 1 / {tokens} tokens\neval time = 1 / {output_tokens} runs" + ("\n[end of text]\n" if stderr_eog else ""),
        )

    monkeypatch.setattr(engine, "_run", run)
    return calls


def test_backend_preflight_complete_prompt_no_truncation(monkeypatch):
    calls = install_backend(monkeypatch, tokens=1792)
    with pytest.raises(engine.GenerativeModelError) as error:
        backend.generate(backend.render_prompt("synthetic"), "e" * 64, source_count=1, source_binding_sha256="b" * 64)
    assert error.value.code == "RAG_GENERATIVE_CONTEXT_EXCEEDED" and len(calls) == 1


@pytest.mark.parametrize("stderr_eog", [False, True])
def test_actual_command_protocol_uses_same_dynamic_grammar_and_eog_proof(monkeypatch, stderr_eog):
    stdout = '{"answer":"合成答案[1]"}' + ("" if stderr_eog else "\n[end of text]\n")
    calls = install_backend(monkeypatch, stdout=stdout, stderr_eog=stderr_eog)
    output = backend.generate(backend.render_prompt("synthetic"), "e" * 64, source_count=1, source_binding_sha256="b" * 64)
    assert len(calls) == 2 and output["sampling_grammar_sha256"] == digest(backend.sampling_grammar(1))
    assert output["source_binding_sha256"] == "b" * 64 and output["source_count"] == 1
    assert output["termination_evidence"] == ("cli-eog-stderr-v3" if stderr_eog else "cli-eog-stdout-v3")
    assert output["fresh_inference"] is True and output["postprocessing_repair"] is False


@pytest.mark.parametrize(
    "stdout,output_tokens", [('{"answer":"无引用"}\n[end of text]\n', 12), ('{"answer":"事实[1]"}', 12), ('{"answer":"事实[1]"}', 256)]
)
def test_failed_native_protocol_diagnostic_does_not_change_error(monkeypatch, stdout, output_tokens):
    install_backend(monkeypatch, stdout=stdout, output_tokens=output_tokens)
    seen = []
    monkeypatch.setattr(backend, "capture_rejected_native", lambda raw, evidence, **kwargs: seen.append((raw, evidence)))
    with pytest.raises(engine.GenerativeModelError) as error:
        backend.generate(backend.render_prompt("synthetic"), "e" * 64, source_count=1, source_binding_sha256="b" * 64)
    assert seen[0][0] == stdout and seen[0][1]["input_digest"] == "b" * 64
    assert stdout not in str(error.value) and "prompt" not in seen[0][1]


def test_private_diagnostic_is_default_off_scoped_and_redacted(monkeypatch, tmp_path):
    from runtime.execution import builder_local_diagnostics as local

    raw = "Bearer synthetic-secret " + "事实[2]"
    assert backend.capture_rejected_native(raw, {}) is None
    monkeypatch.setenv("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS", "1")
    monkeypatch.setenv("RUNTIME_BUILDER_DIAGNOSTIC_DIR", str(tmp_path / "private"))
    monkeypatch.setenv("RUNTIME_ENV", "dev")
    monkeypatch.delenv("PLATFORM_ENV", raising=False)
    assert backend.capture_rejected_native(raw, {}) is None
    with local.verified_request_scope(tenant_id="default", subject="human:alice", scope_id="a" * 64):
        name = backend.capture_rejected_native(raw, {"input_digest": "b" * 64, "prompt_sha256": "c" * 64, "schema_sha256": "d" * 64})
    path = tmp_path / "private" / name
    record = json.loads(path.read_text())
    assert "synthetic-secret" not in path.read_text() and record["raw_output_sha256"] == digest(raw)
    assert record["captured_native_sha256"] != record["raw_output_sha256"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert record["confirmable"] is False and record["executes_actions"] is False


async def test_async_cancellation_waits_for_actual_worker_cleanup(monkeypatch):
    entered, exited = threading.Event(), threading.Event()

    def standin(*args, **kwargs):
        assert kwargs == {"source_count": 1, "source_binding_sha256": "b" * 64}
        entered.set()
        try:
            assert engine._thread_state.cancel.wait(2)
            raise engine.GenerativeModelError("RAG_GENERATIVE_CANCELLED", "synthetic cancel")
        finally:
            exited.set()

    monkeypatch.setattr(backend, "generate", standin)
    task = asyncio.create_task(backend.generate_async("unused protocol test", "e" * 64, source_count=1, source_binding_sha256="b" * 64))
    assert await asyncio.to_thread(entered.wait, 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert exited.is_set()
