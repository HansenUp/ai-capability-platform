"""Public engineering provenance only: real draft Run, mocked final inference."""

import asyncio
import hashlib
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from sqlalchemy import select
from test_r2_draft_real_execution import owner, seed  # noqa: F401 - signed owner fixture

from runtime import draft_execution
from runtime.execution import local_generation as chat
from runtime.quality import common
from runtime.rag import generative_model as model
from runtime.state import db

PERSONA = "Public engineering persona: retain this full sentence and Unicode 样例."
USER = "Public engineering user request, distinct from persona."
SENTINEL = "scripted-inference-sentinel"


@pytest.mark.parametrize("include_receipt", [False, True])
def test_real_draft_snapshot_to_complete_preserves_persona_user_and_manifest(owner, monkeypatch, tmp_path, include_receipt):  # noqa: F811
    spec = model.public_manifest()
    manifest = spec["manifest_digest"]
    monkeypatch.setenv("RUNTIME_LOCAL_GENERATION", "1")
    captured = []
    synthetic_receipts = []
    verified_manifests = []
    absent_weights = tmp_path / "intentionally-absent-local-weights"
    monkeypatch.setenv("RUNTIME_RAG_GENERATIVE_ROOT", str(absent_weights))

    def verify_expected_manifest(digest):
        assert digest == manifest, "Execution replaced the expected locked manifest"
        verified_manifests.append(digest)
        return deepcopy(spec)

    monkeypatch.setattr(model, "verify_model", verify_expected_manifest)

    def no_binary(*args, **kwargs):
        raise AssertionError("No tokenizer or model process is authorized by this engineering test")

    def generate(formatted, digest):
        captured.append((formatted, digest))
        output = {"text": SENTINEL, "input_tokens": 31, "output_tokens": 4, "model": spec["model_id"]}
        if include_receipt:
            receipt = {
                "protocol": "c-synthetic-sink-fixture-v1",
                "explicit_test_double": True,
                "prompt_file_sha256": hashlib.sha256(formatted.encode()).hexdigest(),
                "prompt_text_canonical_digest": common.digest(formatted),
                "model_manifest_digest": digest,
            }
            synthetic_receipts.append(deepcopy(receipt))
            output["execution_receipt"] = receipt
        return output

    monkeypatch.setattr(model, "_run", no_binary)
    monkeypatch.setattr(chat, "_generate", generate)

    async def run():
        row = await seed(owner, {"data_class": "public", "local_generation": {"policy": chat.POLICY, "model_digest": manifest}})
        async with db.SessionLocal() as session:
            stored = await session.get(db.DebugAttempt, row.attempt_id)
            snapshot = {**stored.snapshot, "system_prompt": PERSONA, "model_alias": "local-qwen"}
            stored.snapshot = snapshot
            stored.snapshot_digest = common.digest({key: snapshot[key] for key in ("system_prompt", "model_alias", "harness", "config")})
            stored.input_text = USER
            await session.commit()
            await session.refresh(stored)
            row = stored
        result = await draft_execution.execute(row, owner)
        assert result["run_state"] == "completed" and result["text"] == SENTINEL
        expected = "<|im_start|>system\n" + PERSONA + "<|im_end|>\n<|im_start|>user\n" + USER + "<|im_end|>\n<|im_start|>assistant\n"
        assert captured == [(expected, manifest)]
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, result["run_id"])
            restored = await draft_execution.load_for_run(run, owner)
            assert restored.system_prompt == PERSONA
            assert restored.config["local_generation"]["model_digest"] == manifest
            initial = await session.get(db.RunInput, run.run_id)
            assert initial.messages == [{"role": "user", "content": USER}]
            events = list((await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run.run_id))).all())
            request = next(e.payload for e in events if e.type == "model.request")
            assert request["local_generation"]["prompt_sha256"] == common.digest(expected)
            assert request["local_generation"]["model_digest"] == manifest
            response = next(e.payload for e in events if e.type == "model.response")
            if include_receipt:
                assert response["local_generation_execution_receipt"] == synthetic_receipts[0]
                assert response["local_generation_execution_receipt"]["explicit_test_double"] is True
                request_seq = next(e.seq for e in events if e.type == "model.request")
                assert response["local_generation_execution_binding"] == {
                    "run_id": run.run_id,
                    "model_request_seq": request_seq,
                    "agent_id": row.source_agent,
                    "version": row.source_version,
                }
            else:
                assert "local_generation_execution_receipt" not in response
                assert "local_generation_execution_binding" not in response
            assert await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == row.source_agent)) is None

    asyncio.run(run())
    assert verified_manifests and set(verified_manifests) == {manifest}
    assert not absent_weights.exists(), "Engineering test must not read, download or create model weights"


def test_cli_file_and_flags_preserve_formatted_prompt_without_process(monkeypatch):
    formatted = "<|im_start|>system\n" + PERSONA + "<|im_end|>\n<|im_start|>user\n" + USER + "<|im_end|>\n<|im_start|>assistant\n"
    manifest = "d" * 64
    spec = {"tokenizer_executable": "tokenizer", "executable": "generator", "weight": "weights.gguf", "model_id": "public-scripted-model"}
    spec["files"] = {
        spec["executable"]: {"sha256": "a" * 64},
        spec["tokenizer_executable"]: {"sha256": "b" * 64},
        spec["weight"]: {"sha256": "c" * 64},
    }
    seen = []
    monkeypatch.setattr(
        model, "verify_model", lambda digest: spec if digest == manifest else (_ for _ in ()).throw(AssertionError("manifest replaced"))
    )
    monkeypatch.setattr(model, "_inference_slot", nullcontext)
    monkeypatch.setattr(model, "_snapshot", lambda source, target, locked: target.mkdir())

    def fake_run(command, environment):
        assert Path(command[command.index("-f") + 1]).read_text() == formatted
        assert "--offline" in command and "--no-escape" in command
        seen.append(command)
        if "--ids" in command:
            return CompletedProcess(command, 0, stdout="[1,2,3]", stderr="")
        assert "--no-conversation" in command and "--no-display-prompt" in command
        assert command[command.index("-n") + 1] == "256"
        return CompletedProcess(command, 0, stdout=SENTINEL, stderr="prompt eval time = 1 / 31 tokens\neval time = 1 / 4 runs")

    monkeypatch.setattr(model, "_run", fake_run)
    result = chat._generate(formatted, manifest)
    assert result["text"] == SENTINEL and len(seen) == 2
