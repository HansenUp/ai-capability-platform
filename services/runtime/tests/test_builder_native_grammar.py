"""Pinned compiler contract, local actual conversion and reference denial."""
import hashlib
import json

import pytest

from runtime.execution import builder_native_grammar as compiler


def test_actual_local_cpp_conversion_matches_locked_grammar():
    text = compiler.compile_schema('{"type":"object","properties":{"ready":{"const":true}},'
                                   '"required":["ready"],"additionalProperties":false}')
    assert compiler.compiler_digest() == compiler.DIGEST
    assert 'ready ::= "true"' in text and 'root ::= "{"' in text
    assert compiler.compile_schema('{"const":false}').splitlines() == [
        'root ::= "false"', r'space ::= | " " | "\n"{1,2} [ \t]{0,20}']


@pytest.mark.parametrize("schema", ['{"$ref":"https://example.invalid/schema"}',
    '{"properties":{"nested":{"$ref":"file:///tmp/anything"}}}',
    '{"allOf":[{"$ref":"../relative"}]}', '[]'])
def test_external_or_nonobject_schema_never_invokes_compiler(schema, monkeypatch):
    def forbidden():
        raise AssertionError("must reject before local execution")
    monkeypatch.setattr(compiler, "verify", forbidden)
    with pytest.raises(ValueError):
        compiler.compile_schema(schema)


def test_manifest_change_cannot_authorize_another_compiler(tmp_path, monkeypatch):
    path = tmp_path / "docs/models/builder-native-grammar-b10566-v2.json"
    path.parent.mkdir(parents=True)
    value = compiler.manifest()
    value["executable"] = "caller-selected"
    content = {key: item for key, item in value.items() if key != "manifest_digest"}
    value["manifest_digest"] = hashlib.sha256(compiler.canonical(content)).hexdigest()
    path.write_text(json.dumps(value))
    monkeypatch.setattr(compiler, "source_root", lambda: tmp_path)
    with pytest.raises(ValueError, match="contract changed"):
        compiler.compiler_digest()


def test_changed_live_executable_is_rejected_before_private_execution(tmp_path, monkeypatch):
    fake = tmp_path / "actual_converter"
    fake.write_bytes(b"changed-after-verification")
    fake.chmod(0o700)
    monkeypatch.setattr(compiler, "verify", lambda: fake)

    def forbidden(*args):
        raise AssertionError("unverified executable must never run")

    monkeypatch.setattr(compiler.engine, "_run", forbidden)
    with pytest.raises(ValueError, match="snapshot source changed"):
        compiler.compile_schema('{"const":true}')
