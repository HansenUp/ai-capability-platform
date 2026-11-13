"""Safety boundaries for the opt-in real process recovery drill (no Docker here)."""

import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/verify_r2_isolated_recovery.py"
spec = importlib.util.spec_from_file_location("r2_recovery_drill", SCRIPT)
assert spec is not None and spec.loader is not None
drill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drill)


def scope(tmp_path, monkeypatch, redis_url="redis://127.0.0.1:1234/0", issuer="http://127.0.0.1:2345"):
    monkeypatch.setattr(drill.tempfile, "gettempdir", lambda: str(tmp_path))
    directory = tmp_path / "r2-isolated-recovery-unit"
    directory.mkdir()
    (directory / "scope.json").write_text(json.dumps({"redis_url": redis_url, "issuer": issuer}))
    return directory


def test_child_rejects_non_private_directory(tmp_path):
    with pytest.raises(ValueError, match="private temporary"):
        drill.validate_child_scope(tmp_path, "redis://127.0.0.1:1234/0", "http://127.0.0.1:2345")


@pytest.mark.parametrize("remote", ["redis://shared.example:6379/0", "redis://secret@127.0.0.1:6379/0", "http://127.0.0.1:6379"])
def test_child_rejects_shared_or_credential_endpoint(tmp_path, monkeypatch, remote):
    directory = scope(tmp_path, monkeypatch, redis_url=remote)
    with pytest.raises(ValueError, match="loopback"):
        drill.validate_child_scope(directory, remote, "http://127.0.0.1:2345")


def test_child_rejects_endpoint_scope_substitution(tmp_path, monkeypatch):
    directory = scope(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="parent-owned scope"):
        drill.validate_child_scope(directory, "redis://127.0.0.1:9999/0", "http://127.0.0.1:2345")


def test_child_discards_inherited_integration_settings(tmp_path, monkeypatch):
    directory = scope(tmp_path, monkeypatch)
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setenv("DATABASE_URL", "mysql://shared/production")
    monkeypatch.setenv("VAULT_TOKEN", "synthetic-secret")
    monkeypatch.setenv("REDIS_URL_FILE", "/shared/redis")
    monkeypatch.setenv("CONSOLE_URL", "https://shared")
    drill.configure(directory, "redis://127.0.0.1:1234/0", "http://127.0.0.1:2345", "drill-a")
    assert os.environ["DATABASE_URL"] == f"sqlite+aiosqlite:///{directory}/runtime.db"
    assert not {"VAULT_TOKEN", "REDIS_URL_FILE", "CONSOLE_URL"} & os.environ.keys()
    assert os.environ["AUTH_REQUIRED"] == "true"
    assert os.environ["RUNTIME_ENV"] == "dev"
