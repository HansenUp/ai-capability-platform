"""Offline CLI prompt boundary with fake locks, snapshots and process runner only."""

import hashlib
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.execution import local_generation as generation


@pytest.fixture(scope="session", autouse=True)
def demo_agent():
    """This pure boundary never provisions a DB or model-backed demo."""
    return None


@pytest.fixture
def fake_cli(monkeypatch):
    manifest = "d" * 64
    spec = {
        "model_id": "synthetic-locked-model",
        "tokenizer_executable": "fake-tokenizer",
        "executable": "fake-generator",
        "weight": "fake.gguf",
    }
    spec["files"] = {
        spec[k]: {"sha256": hashlib.sha256(b"synthetic, never executable").hexdigest()}
        for k in ("executable", "tokenizer_executable", "weight")
    }
    manifest = generation._canonical_digest(spec)
    spec["manifest_digest"] = manifest
    state = {
        "spec": spec,
        "verify": [],
        "snapshots": [],
        "calls": [],
        "stderr": "prompt eval time = 1 ms / 47 tokens\neval time = 1 ms / 6 runs\n",
    }

    def verify(value):
        assert value == manifest
        state["verify"].append(value)
        return spec

    def snapshot(source, target, selected):
        assert source == "/synthetic-model-root" and selected is spec
        target.mkdir()
        for name in (spec["tokenizer_executable"], spec["executable"], spec["weight"]):
            (target / name).write_bytes(b"synthetic, never executable")
        state["snapshots"].append(target)

    def run(args, environment):
        prompt = Path(args[args.index("-f") + 1])
        state["calls"].append(
            {"args": list(args), "environment": dict(environment), "prompt_bytes": prompt.read_bytes(), "prompt_path": prompt}
        )
        assert Path(args[0]).parent == state["snapshots"][0]
        assert Path(args[args.index("-m") + 1]) == state["snapshots"][0] / spec["weight"]
        assert prompt.parent == state["snapshots"][0].parent
        stage = "tokenizer" if args[0].endswith("fake-tokenizer") else "generation"
        if state.get("mutate") == stage:
            prompt.write_text("replaced prompt", encoding="utf-8")
        if args[0].endswith("fake-tokenizer"):
            return SimpleNamespace(returncode=0, stdout="[1,2,3]", stderr="")
        return SimpleNamespace(returncode=0, stdout="原始合成回答[end of text]", stderr=state["stderr"])

    monkeypatch.setattr(generation.model, "verify_model", verify)
    monkeypatch.setattr(generation.model, "_root", lambda: Path("/synthetic-model-root"))
    monkeypatch.setattr(generation.model, "_snapshot", snapshot)
    monkeypatch.setattr(generation.model, "_inference_slot", nullcontext)
    monkeypatch.setattr(generation.model, "_run", run)
    return manifest, state


def test_generate_cli_reads_complete_original_chatml_file_and_reports_process_token_counts(fake_cli):
    manifest, state = fake_cli
    persona = "  仅回复固定合成标记。\n保留人设换行与空格。  "
    user = '独立输入：\n反斜杠 \\ 与引号 "保持原样"'
    formatted = "".join(
        text for _, text in generation.prompt_parts(SimpleNamespace(system_prompt=persona), [{"role": "user", "content": user}])
    )
    expected = "<|im_start|>system\n" + persona + "<|im_end|>\n<|im_start|>user\n" + user + "<|im_end|>\n<|im_start|>assistant\n"
    assert formatted == expected
    result = generation._generate(formatted, manifest)
    assert {k: result[k] for k in ("text", "input_tokens", "output_tokens", "model")} == {
        "text": "原始合成回答",
        "input_tokens": 47,
        "output_tokens": 6,
        "model": "synthetic-locked-model",
    }
    receipt = result["execution_receipt"]
    generation.validate_execution_receipt(
        receipt, formatted=expected, expected_manifest=manifest, expected_spec=state["spec"], output_text=result["text"], usage=result
    )
    assert receipt["prompt_file_sha256"] == hashlib.sha256(expected.encode()).hexdigest()
    assert receipt["prompt_file_sha256"] != receipt["prompt_text_canonical_digest"]
    assert receipt["stdout_sha256"] == hashlib.sha256("原始合成回答[end of text]".encode()).hexdigest()
    assert receipt["artifact_evidence"] == "verified-snapshot-manifest"
    assert state["verify"] == [manifest] and len(state["snapshots"]) == 1 and len(state["calls"]) == 2
    assert all(call["prompt_bytes"] == expected.encode("utf-8") for call in state["calls"])
    assert state["calls"][0]["prompt_path"] == state["calls"][1]["prompt_path"]
    tokenizer, generator = [call["args"] for call in state["calls"]]
    assert {"--ids", "--offline", "--no-escape"} <= set(tokenizer)
    assert {"--offline", "--no-conversation", "--no-display-prompt", "--no-escape", "--no-context-shift"} <= set(generator)
    assert generator[generator.index("--temp") + 1] == "0"
    assert all(set(call["environment"]) == {"PATH", "HOME", "TMPDIR", "LC_ALL"} for call in state["calls"])
    assert not state["snapshots"][0].exists() and not state["calls"][0]["prompt_path"].exists()


@pytest.mark.parametrize(
    "stderr,code",
    [
        ("eval time = 1 ms / 6 runs", "LOCAL_GENERATION_FAILED"),
        ("prompt eval time = 1 ms / 47 tokens", "LOCAL_GENERATION_FAILED"),
        ("prompt eval time = 1 ms / 47 tokens\neval time = 1 ms / 256 runs", "LOCAL_GENERATION_INCOMPLETE"),
    ],
)
def test_process_token_evidence_is_required_and_exhaustion_is_not_completed(fake_cli, stderr, code):
    manifest, state = fake_cli
    state["stderr"] = stderr
    with pytest.raises(generation.LocalGenerationError) as caught:
        generation._generate("<|im_start|>system\n合成<|im_end|>\n", manifest)
    assert caught.value.code == code and len(state["calls"]) == 2


@pytest.mark.parametrize("stage", ["tokenizer", "generation"])
def test_prompt_file_replacement_is_not_reported_as_original_input(fake_cli, stage):
    manifest, state = fake_cli
    state["mutate"] = stage
    with pytest.raises(generation.LocalGenerationError) as caught:
        generation._generate("original public prompt", manifest)
    assert caught.value.code == "LOCAL_GENERATION_PROMPT_CHANGED"
    assert len(state["calls"]) == (1 if stage == "tokenizer" else 2)


@pytest.mark.parametrize("mutation", ["prompt", "manifest", "artifact", "argv", "text", "usage", "extra", "digest"])
def test_receipt_self_rehash_cannot_replace_independent_original_bindings(fake_cli, mutation):
    manifest, state = fake_cli
    original = generation._generate("original public prompt", manifest)
    receipt = deepcopy(original["execution_receipt"])
    if mutation == "prompt":
        receipt["prompt_file_sha256"] = "a" * 64
    elif mutation == "manifest":
        receipt["manifest_digest"] = "a" * 64
    elif mutation == "artifact":
        receipt["artifact_sha256"]["weight"] = "a" * 64
    elif mutation == "argv":
        receipt["generation_argv"].remove("--offline")
    elif mutation == "text":
        receipt["text_sha256"] = "a" * 64
    elif mutation == "usage":
        receipt["output_tokens"] = 7
    elif mutation == "extra":
        receipt["authorizes_actions"] = True
    else:
        receipt["receipt_digest"] = "a" * 64
    if mutation != "digest":
        receipt["receipt_digest"] = generation._canonical_digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
    with pytest.raises(generation.LocalGenerationError) as caught:
        generation.validate_execution_receipt(
            receipt,
            formatted="original public prompt",
            expected_manifest=manifest,
            expected_spec=state["spec"],
            output_text=original["text"],
            usage=original,
        )
    assert caught.value.code == "LOCAL_GENERATION_RECEIPT_INVALID"
