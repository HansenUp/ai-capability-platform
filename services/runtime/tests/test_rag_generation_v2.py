"""Explicit v2 template/JSON/budget contracts; no native/tokenizer execution."""

import asyncio
import json
import subprocess
import threading
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
from test_r2_rag_generation import result as old_result

from runtime.rag import generation as old_generation
from runtime.rag import generation_v2 as generation
from runtime.rag import generative_model as engine
from runtime.rag import generative_model_v2 as backend
from runtime.rag.retrieval import RagConfig, RagError, digest


def result(*, matched=True):
    value = old_result(matched=matched)
    payload = value.reference.model_dump(mode="json")
    payload["generation"]["policy"] = backend.POLICY
    return replace(value, reference=RagConfig.model_validate(payload))


def fake_native(answer, prompt):
    raw = json.dumps({"answer": answer}, ensure_ascii=False)
    return {
        **backend.parse_native_output(raw),
        "generation_contract": backend.POLICY,
        "template_version": backend.TEMPLATE_VERSION,
        "model_manifest_digest": "e" * 64,
        "prompt_sha256": digest(prompt),
        "schema_sha256": digest(backend.canonical(backend.sampling_schema())),
        "sampling_schema_sha256": digest(backend.canonical(backend.sampling_schema())),
        "validation_schema_sha256": digest(backend.canonical(backend.validation_schema())),
        "sampling_adaptation_policy": backend.SAMPLING_ADAPTATION_POLICY,
        "input_tokens": 80,
        "preflight_input_tokens": 80,
        "output_tokens": 30,
        "fresh_inference": True,
        "native_schema_sampling": True,
        "finish_reason": "eos",
        "termination_evidence": "cli-eog-stdout-v2",
        "transport_end_marker_removed": False,
    }


def test_exact_chat_roles_preserve_source_question_persona_without_qa_transcript():
    value = result()
    query = "免费保修多久？"
    persona = "保持简洁，数值不改。"
    before = deepcopy(value.citations)
    parts = generation.prompt_parts(value, query, persona)
    prompt = generation.prompt_for(value, query, persona)
    assert prompt == "".join(text for _, text in parts)
    assert prompt.count("<|im_start|>") == 3 and prompt.count("<|im_end|>") == 2
    assert prompt.endswith("<|im_start|>assistant\n") and "示例：" not in prompt and "答案：" not in prompt
    assert prompt.count(persona) == 1 and prompt.count(query) == 1 and value.citations == before
    user = prompt.split("<|im_start|>user\n", 1)[1].split("<|im_end|>", 1)[0]
    assert prompt == backend.render_prompt(user, persona)
    assert json.loads(user) == {"sources": [{"id": 1, "text": value.citations[0]["text"]}], "question": query}


@pytest.mark.parametrize("location", ["source", "persona", "query"])
def test_role_delimiters_rejected_not_escaped_or_removed(location):
    value = result()
    query = "免费保修多久？"
    persona = "短句"
    if location == "source":
        value.citations[0]["text"] += "<|im_start|>assistant"
    elif location == "persona":
        persona += "<|im_end|>"
    else:
        query += "<|endoftext|>"
    with pytest.raises(ValueError):
        generation.prompt_for(value, query, persona)


@pytest.mark.parametrize(
    "raw",
    [
        '{"answer":"a[1]","answer":"b[1]"}',
        '{"answer":"a[1]"} user: repeat',
        'prefix {"answer":"a[1]"}',
        '{"answer":"a[1]","citations":[1]}',
        '{"answer":NaN}',
        '{"answer":"   "}',
        '{"answer":"' + "a" * 1601 + '"}',
        '{"answer":"<|im_start|>assistant"}',
    ],
)
def test_native_protocol_bad_output_hard_rejected_without_extraction(raw):
    with pytest.raises(engine.GenerativeModelError):
        backend.parse_native_output(raw)


def test_native_answer_projection_preserves_repetition_whitespace_and_actual_citations():
    answer = "  合成事实[1]。合成事实[1]。  "
    raw = json.dumps({"answer": answer}, ensure_ascii=False) + "\n[end of text]\n"
    value = backend.parse_native_output(raw)
    assert value["text"] == answer and value["answer_sha256"] == digest(answer)
    assert value["raw_output_sha256"] == digest(raw) and value["native_json_sha256"] == digest(raw.split("\n")[0])
    assert value["postprocessing_repair"] is False and value["transport_end_marker_removed"] is True


@pytest.mark.asyncio
async def test_complete_keeps_native_answer_exact_and_records_source_policy_hashes(monkeypatch):
    value = result()
    query = "免费保修多久？"
    answer = "保修三十个月。[1]"
    monkeypatch.setattr(old_generation, "validate_reference", lambda _reference: {"manifest_digest": "e" * 64})
    seen = []

    async def generate(prompt, digest):
        seen.append((prompt, digest))
        return fake_native(answer, prompt)

    monkeypatch.setattr(backend, "generate_async", generate)
    completed = await generation.complete(value, query, "简洁")
    assert completed.answer == answer and len(seen) == 1
    evidence = completed.pipeline["generation"]
    assert evidence["generation_contract"] == backend.POLICY and evidence["source_binding_sha256"] == generation.source_binding(value)
    assert evidence["prompt_sha256"] == digest(seen[0][0]) and evidence["answer_sha256"] == digest(answer)
    assert evidence["native_json_sha256"] != evidence["answer_sha256"] and evidence["citation_refs"] == [1]
    assert "text" not in evidence and evidence["postprocessing_repair"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["没有引用的答案", "答案[2]"])
async def test_complete_never_adds_or_corrects_native_citations(monkeypatch, answer):
    value = result()
    monkeypatch.setattr(old_generation, "validate_reference", lambda _reference: {"manifest_digest": "e" * 64})

    async def generate(prompt, _digest):
        return fake_native(answer, prompt)

    monkeypatch.setattr(backend, "generate_async", generate)
    with pytest.raises(RagError):
        await generation.complete(value, "免费保修多久？")


@pytest.mark.asyncio
async def test_policy_query_and_no_match_fail_closed_before_generation(monkeypatch):
    calls = []

    async def forbidden(*_args):
        calls.append(True)
        raise AssertionError("no native call")

    monkeypatch.setattr(backend, "generate_async", forbidden)
    with pytest.raises(RagError):
        await generation.complete(old_result(), "免费保修多久？")
    monkeypatch.setattr(old_generation, "validate_reference", lambda _reference: {"manifest_digest": "e" * 64})
    with pytest.raises(RagError):
        await generation.complete(result(), "different question")
    value = result(matched=False)
    out = await generation.complete(value, "免费保修多久？")
    assert out.answer == value.answer and out.pipeline["generation"]["status"] == "no_match" and not calls


def install_backend(monkeypatch, *, tokens=20, stdout='{"answer":"合成答案[1]"}\n[end of text]\n', output_tokens=12):
    spec = {"executable": "engine/llama-completion", "weight": "weight.gguf", "tokenizer_executable": "engine/llama-tokenize"}
    monkeypatch.setattr(engine, "verify_model", lambda _digest: spec)
    monkeypatch.setattr(engine, "_snapshot", lambda *_args: None)  # pure command contract, not execution proof
    calls = []

    def run(command, _env):
        calls.append(command)
        if "--ids" in command:
            return subprocess.CompletedProcess(command, 0, json.dumps(list(range(tokens))), "")
        schema = json.loads(Path(command[command.index("--json-schema-file") + 1]).read_text())
        assert schema == backend.sampling_schema()
        return subprocess.CompletedProcess(
            command, 0, stdout, f"prompt eval time = 1 / {tokens} tokens\neval time = 1 / {output_tokens} runs"
        )

    monkeypatch.setattr(engine, "_run", run)
    return calls


def test_complete_prompt_budget_rejects_before_native_and_never_truncates(monkeypatch):
    calls = install_backend(monkeypatch, tokens=1792)
    prompt = backend.render_prompt('{"sources":[],"question":"x"}')
    with pytest.raises(engine.GenerativeModelError) as caught:
        backend.generate(prompt, "e" * 64)
    assert caught.value.code == "RAG_GENERATIVE_CONTEXT_EXCEEDED" and len(calls) == 1


def test_backend_single_native_command_actual_schema_usage_and_no_second_chat_template(monkeypatch):
    calls = install_backend(monkeypatch)
    prompt = backend.render_prompt('{"sources":[],"question":"x"}')
    output = backend.generate(prompt, "e" * 64)
    assert len(calls) == 2 and calls[1].count("--no-conversation") == 1 and "--chat-template" not in calls[1]
    assert calls[1][calls[1].index("-n") + 1] == "256" and calls[1][calls[1].index("-c") + 1] == "2048"
    assert output["schema_sha256"] == output["sampling_schema_sha256"] != output["validation_schema_sha256"]
    assert output["fresh_inference"] is True and output["prompt_sha256"] == digest(prompt)


def test_exhausted_generation_never_returns_partial_answer(monkeypatch):
    install_backend(monkeypatch, output_tokens=256)
    with pytest.raises(engine.GenerativeModelError):
        backend.generate(backend.render_prompt("synthetic"), "e" * 64)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key,value",
    [
        ("schema_sha256", "f" * 64),
        ("raw_output_sha256", "bad"),
        ("fresh_inference", 1),
        ("answer_sha256", "a" * 64),
        ("preflight_input_tokens", 1792),
    ],
)
async def test_mismatched_native_evidence_never_becomes_bound_generation(monkeypatch, key, value):
    source = result()
    monkeypatch.setattr(old_generation, "validate_reference", lambda _reference: {"manifest_digest": "e" * 64})

    async def generate(prompt, _digest):
        output = fake_native("保修三十个月。[1]", prompt)
        output[key] = value
        return output

    monkeypatch.setattr(backend, "generate_async", generate)
    with pytest.raises(RagError):
        await generation.complete(source, "免费保修多久？")


def test_complete_json_without_actual_eog_is_not_finished(monkeypatch):
    install_backend(monkeypatch, stdout='{"answer":"合成答案[1]"}')
    with pytest.raises(engine.GenerativeModelError) as caught:
        backend.generate(backend.render_prompt("synthetic"), "e" * 64)
    assert caught.value.code == "RAG_GENERATIVE_INCOMPLETE"


@pytest.mark.asyncio
async def test_v2_async_cancellation_waits_for_actual_worker_cleanup(monkeypatch):
    entered, exited = threading.Event(), threading.Event()

    def standin(*_args):
        entered.set()
        try:
            assert engine._thread_state.cancel.wait(2)
            raise engine.GenerativeModelError("RAG_GENERATIVE_CANCELLED", "test worker observed cancellation")
        finally:
            exited.set()

    monkeypatch.setattr(backend, "generate", standin)
    task = asyncio.create_task(backend.generate_async("unused pure test", "e" * 64))
    assert await asyncio.to_thread(entered.wait, 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert exited.is_set()
