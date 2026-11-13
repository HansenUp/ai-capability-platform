import asyncio
import hashlib
import json
import os
import stat
import time

import pytest
from pydantic import BaseModel, ValidationError

from runtime.execution import builder_local_diagnostics as local
from runtime.execution.builder_plan_diagnostics import describe_failure


@pytest.fixture
def configured(tmp_path, monkeypatch):
    path = tmp_path / "private"
    monkeypatch.setenv("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS", "1")
    monkeypatch.setenv("RUNTIME_BUILDER_DIAGNOSTIC_DIR", str(path))
    monkeypatch.setenv("RUNTIME_ENV", "dev")
    monkeypatch.delenv("PLATFORM_ENV", raising=False)
    return path


def scope(**kwargs):
    return local.verified_request_scope(tenant_id="default",subject="human:alice",scope_id="a"*64,**kwargs)


def capture(raw="bad native text", **kwargs):
    return local.capture_failure(raw_native=raw, inference_evidence={"input_digest":"b"*64,
        "model_selection":"qwen2.5-14b","planning_policy":"builder-declarative-intent-v8", "input_tokens":123,
        "headers":{"Authorization":"never stored"},"prompt":"never stored"},
        failure_stage="intent_compile",diagnostic=describe_failure(ValueError("secret reason"),stage="intent_compile"),**kwargs)


def test_default_off_scope_required_and_context_reset(configured, monkeypatch):
    assert capture() is None
    with scope():
        monkeypatch.delenv("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS")
        assert capture() is None
        monkeypatch.setenv("RUNTIME_BUILDER_LOCAL_DIAGNOSTICS","1")
        assert capture() is not None
    assert capture() is None


def test_original_hash_redacted_hash_and_private_permissions(configured):
    secret = "private-credential-value"  # noqa: S105 - synthetic redaction fixture
    raw = 'Bearer opaque-secret '+secret+' '+('a'*20+'.'+'b'*20+'.'+'c'*20)
    with scope(credentials=(secret,)):
        name = capture(raw)
    value = json.loads((configured/name).read_text())
    text = (configured/name).read_text()
    assert secret not in text and "opaque-secret" not in text
    assert value["native_redacted"] is True
    assert value["raw_output_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert value["captured_native_sha256"] == hashlib.sha256(value["native_untrusted_text"].encode()).hexdigest()
    assert value["captured_native_sha256"] != value["raw_output_sha256"]
    assert "headers" not in value and "prompt" not in value and "secret reason" not in text
    assert stat.S_IMODE(configured.stat().st_mode) == 0o700
    assert stat.S_IMODE((configured/name).stat().st_mode) == 0o600
    assert value["confirmable"] is False and value["executes_actions"] is False


@pytest.mark.parametrize("mode", ["prod", "symlink", "world_readable", "relative"])
def test_unsafe_destination_fails_closed(configured,monkeypatch,mode):
    if mode == "prod":
        monkeypatch.setenv("RUNTIME_ENV","prod")
    elif mode == "relative":
        monkeypatch.setenv("RUNTIME_BUILDER_DIAGNOSTIC_DIR","relative")
    elif mode == "symlink":
        target = configured.parent / "elsewhere"
        target.mkdir()
        configured.symlink_to(target,target_is_directory=True)
    else:
        configured.mkdir(mode=0o755)
    with scope():
        assert capture() is None


def test_native_and_retention_budgets_and_ttl(configured):
    with scope():
        first = capture("x"*20000)
        value=json.loads((configured/first).read_text())
        assert len(value["native_untrusted_text"].encode()) == local.MAX_NATIVE_BYTES
        assert value["native_truncated"] is True
        os.utime(configured/first,(time.time()-local.TTL_SECONDS-1,)*2)
        for _ in range(20):
            assert capture() is not None
    files=list(configured.glob("*.json"))
    assert len(files) == local.MAX_FILES and not (configured/first).exists()
    assert sum(p.stat().st_size for p in files) <= local.MAX_TOTAL_BYTES


def test_scope_propagates_to_thread_and_is_not_global(configured):
    async def worker():
        with scope():
            return await asyncio.to_thread(capture)
    assert asyncio.run(worker()) is not None
    assert capture() is None


def test_validation_details_never_contain_input_message_or_context():
    class Data(BaseModel):
        count: int
    try:
        Data.model_validate({"count":"supersecret"})
    except ValidationError as error:
        value=describe_failure(error,stage="intent_parse")
    text=json.dumps(value)
    assert "supersecret" not in text and '"msg"' not in text and '"input"' not in text
    assert value["reason_code"] == "SCHEMA_VALIDATION_REJECTED"
    assert value["validation_errors"] == [{"type":"int_parsing","location":["count"]}]


def test_capture_io_failure_does_not_change_refusal(configured, monkeypatch):
    def fail(*args,**kwargs):
        raise PermissionError("unavailable")
    monkeypatch.setattr(local,"_directory",fail)
    with scope():
        assert capture() is None


def test_actual_compiler_rejection_is_locally_replayable_without_public_raw(configured, monkeypatch):
    from test_builder_declarative_v6_integration import body, intent

    from runtime.execution import builder_declarative_intent as decl
    from runtime.execution import builder_planner as planner
    native=intent()
    native["config"]={"kind":"patch","operations":[{"op":"replace","path":["absent"],"value":None}]}
    raw=json.dumps(native)
    monkeypatch.setattr(planner,"infer",lambda *a,**kw:{"raw_output":raw,"evidence":{
        "planning_policy":planner.DECLARATIVE_POLICY_V8}})
    with scope(), pytest.raises(planner.PlannerError) as caught:
        planner.generate(body())
    public=caught.value.failure_evidence
    assert public["code"] == "BUILDER_PATCH_INVALID" and public["failure_stage"] == "patch_compile"
    assert "native_untrusted_text" not in public and "sites" not in public
    record=json.loads(next(configured.glob("*.json")).read_text())
    assert record["failure_stage"] == "intent_compile" and record["native_untrusted_text"] == raw
    assert record["sites"] and record["reason_code"] == "CONTRACT_REJECTED"
    with pytest.raises(ValueError):
        decl.compile_intent(decl.parse(record["native_untrusted_text"]),body())


def test_actual_parse_stage_separate_locally_only(configured,monkeypatch):
    from test_builder_declarative_v6_integration import body

    from runtime.execution import builder_planner as planner
    monkeypatch.setattr(planner,"infer",lambda *a,**kw:{"raw_output":"not JSON","evidence":{
        "planning_policy":planner.DECLARATIVE_POLICY_V8}})
    with scope(), pytest.raises(planner.PlannerError):
        planner.generate(body())
    record=json.loads(next(configured.glob("*.json")).read_text())
    assert record["failure_stage"] == "intent_parse" and record["reason_code"] == "NATIVE_JSON_INVALID"


def test_bearer_header_normalizes_opaque_token_for_redaction(configured):
    with scope(credentials=("Bearer opaque-fixture-value",)):
        name=capture("only opaque-fixture-value echoed")
    assert "opaque-fixture-value" not in (configured/name).read_text()


def test_concurrent_capture_file_and_byte_budgets(configured,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(local,"MAX_TOTAL_BYTES",2000)
    def worker(_):
        with scope():
            return capture()
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(pool.map(worker,range(24)))
    files=list(configured.glob("*.json"))
    assert len(files) <= local.MAX_FILES
    assert sum(path.stat().st_size for path in files) <= 2000



def test_incomplete_native_retained_privately_without_changing_original_code(configured,monkeypatch):
    from contextlib import nullcontext
    from pathlib import Path
    from types import SimpleNamespace

    from test_builder_declarative_v6_integration import body

    from runtime.execution import builder_planner as planner
    monkeypatch.setenv('RUNTIME_BUILDER_PLANNING_POLICY',planner.DECLARATIVE_POLICY)
    monkeypatch.setenv('RUNTIME_BUILDER_MODEL','qwen2.5-14b')
    spec={'manifest_digest':'c'*64,'model_id':'synthetic','weight':'weight.gguf',
        'executable':'engine/completion','tokenizer_executable':'engine/tokenize',
        'parameters':{'max_output_tokens':512,'context_tokens':4096,'timeout_seconds':180,'threads':4}}
    monkeypatch.setattr(planner.builder_model14,'verify',lambda:spec)
    monkeypatch.setattr(planner.builder_model14,'root',lambda:Path('/synthetic'))
    monkeypatch.setattr(planner.model,'_snapshot',lambda *args:None)
    monkeypatch.setattr(planner.model,'_inference_slot',nullcontext)
    def substituted(args,env):
        if '--ids' in args:
            return SimpleNamespace(returncode=0,stdout='[1,2,3]',stderr='')
        return SimpleNamespace(returncode=0,stdout='{"decision":',
            stderr='prompt eval time = 1 / 3 tokens\neval time = 1 / 512 runs')
    monkeypatch.setattr(planner.model,'_run',substituted)
    with scope(),pytest.raises(planner.PlannerError) as caught:
        planner.infer(body())
    assert caught.value.code=='BUILDER_INFERENCE_INCOMPLETE'
    record=json.loads(next(configured.glob('*.json')).read_text())
    assert record['native_untrusted_text']=='{"decision":'
    assert record['failure_stage']=='inference_failure'
    assert record['output_tokens']==512 and record['reason_code']=='NATIVE_INFERENCE_INCOMPLETE'


def test_target_binding_private_exact_and_legacy_unchanged(configured):
    binding = ("run_synthetic_original", "f" * 64, "bounded-cited-chat-json-v3")
    with scope(target_binding=binding):
        name = capture()
    value = json.loads((configured / name).read_text())
    assert (value["target_run_id"], value["target_snapshot_digest"], value["generation_contract"]) == binding
    with scope():
        name = capture()
    legacy = json.loads((configured / name).read_text())
    assert not {"target_run_id", "target_snapshot_digest", "generation_contract"} & legacy.keys()


@pytest.mark.parametrize("binding", [
    ("private prompt", "f" * 64, "bounded-cited-chat-json-v3"),
    ("run_test", "invalid", "bounded-cited-chat-json-v3"),
    ("run_test", "f" * 64, "unknown"),
    ["run_test", "f" * 64, "bounded-cited-chat-json-v3"],
])
def test_target_binding_rejects_unbounded_or_unknown_fields(binding):
    with pytest.raises(ValueError):
        with scope(target_binding=binding):
            pytest.fail("invalid private binding accepted")
