"""Archive extraction guarantees do not depend on application fixtures or network."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import sys
import tarfile
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("r2_candidate_verifier", Path(__file__).resolve().parents[1] / "verify_r2_candidate.py")
assert _spec and _spec.loader
_verifier = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _verifier
_spec.loader.exec_module(_verifier)


def archive(tmp_path, entries):
    path = tmp_path / "source.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for name, kind, value in entries:
            info = tarfile.TarInfo(name)
            info.type = kind
            if kind == tarfile.REGTYPE:
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
            else:
                info.linkname = value
                tar.addfile(info)
    return path


def manifest(path, files):
    return {
        "archive_sha256": _verifier.digest(path),
        "files": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()},
    }


def test_regular_source_hashes_and_executable_bit_only(tmp_path):
    data = b"print('candidate')\n"
    source = archive(tmp_path, [("src/main.py", tarfile.REGTYPE, data)])
    destination = tmp_path / "private"
    result = _verifier.extract_verified(source, manifest(source, {"src/main.py": data}), destination)
    assert result["files"] == 1 and (destination / "src/main.py").read_bytes() == data
    assert (destination / "src/main.py").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "path",
    [
        "../escape",
        "/absolute/escape",
        "a/../../escape",
        "a//b",
        "./a",
        "a/./b",
        "C:/escape",
        "a\\b",
        ".git/config",
        "node_modules/pkg",
        ".venv/bin/python",
    ],
)
def test_noncanonical_or_dependency_paths_rejected(path):
    with pytest.raises(_verifier.CandidateError):
        _verifier.safe_name(path)


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE])
def test_links_and_special_members_never_escape(tmp_path, kind):
    source = archive(tmp_path, [("link", kind, "../external")])
    with pytest.raises(_verifier.CandidateError, match="forbidden"):
        _verifier.extract_verified(source, manifest(source, {"link": b""}), tmp_path / "private")
    assert not (tmp_path / "external").exists()


def test_duplicate_regular_member_rejected(tmp_path):
    source = archive(tmp_path, [("a", tarfile.REGTYPE, b"x"), ("a", tarfile.REGTYPE, b"x")])
    with pytest.raises(_verifier.CandidateError, match="duplicate"):
        _verifier.extract_verified(source, manifest(source, {"a": b"x"}), tmp_path / "private")


def test_missing_extra_and_corrupted_files_rejected(tmp_path):
    source = archive(tmp_path, [("a", tarfile.REGTYPE, b"x")])
    for index, files in enumerate(({"a": b"x", "missing": b""}, {"other": b"x"}, {"a": b"changed"})):
        with pytest.raises(_verifier.CandidateError):
            _verifier.extract_verified(source, manifest(source, files), tmp_path / str(index))


def test_archive_digest_checked_before_creating_destination(tmp_path):
    source = archive(tmp_path, [("a", tarfile.REGTYPE, b"x")])
    data = manifest(source, {"a": b"x"})
    data["archive_sha256"] = "0" * 64
    target = tmp_path / "private"
    with pytest.raises(_verifier.CandidateError, match="archive SHA256"):
        _verifier.extract_verified(source, data, target)
    assert not target.exists()


def test_size_limits_and_existing_root_rejected(tmp_path, monkeypatch):
    source = archive(tmp_path, [("a", tarfile.REGTYPE, b"xx")])
    monkeypatch.setattr(_verifier, "MAX_FILE_BYTES", 1)
    with pytest.raises(_verifier.CandidateError, match="size limit"):
        _verifier.extract_verified(source, manifest(source, {"a": b"xx"}), tmp_path / "private")
    with pytest.raises(FileExistsError):
        _verifier.extract_verified(source, manifest(source, {"a": b"xx"}), tmp_path / "private")


def test_manifest_duplicate_keys_and_invalid_hash_rejected(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text('{"files":{"a":"x","a":"x"},"archive_sha256":"' + "0" * 64 + '"}')
    with pytest.raises(_verifier.CandidateError, match="duplicate"):
        _verifier.load_manifest(path)
    path.write_text(json.dumps({"files": {"a": "not-a-hash"}, "archive_sha256": "0" * 64}))
    with pytest.raises(_verifier.CandidateError, match="hash"):
        _verifier.load_manifest(path)


def test_environment_does_not_inherit_external_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_ADDR", "https://external.invalid")
    monkeypatch.setenv("RUNTIME_TEST_DATABASE_URL", "mysql://external/test")
    monkeypatch.setenv("MODEL_GATEWAY_API_KEY", "do-not-inherit")
    env = _verifier.environment(tmp_path, tmp_path)
    assert "VAULT_ADDR" not in env and "RUNTIME_TEST_DATABASE_URL" not in env and "MODEL_GATEWAY_API_KEY" not in env
    assert env["MODEL_GATEWAY_URL"] == "http://127.0.0.1:1"
    assert env["PYTHONPATH"] == str(tmp_path)


def test_workspace_dependency_overlay_points_to_candidate_sdk(tmp_path):
    candidate, dependencies = tmp_path / "candidate", tmp_path / "installed"
    sdk = candidate / "packages/sdk-web"
    sdk.mkdir(parents=True)
    (sdk / "package.json").write_text('{"name":"@ai-platform/sdk-web"}')
    app = candidate / "apps/console-web"
    app.mkdir(parents=True)
    old_sdk = dependencies / "packages/sdk-web"
    old_sdk.mkdir(parents=True)
    old_link = dependencies / "apps/console-web/node_modules/@ai-platform"
    old_link.mkdir(parents=True)
    (old_link / "sdk-web").symlink_to(old_sdk, target_is_directory=True)
    _verifier.overlay_dependencies(candidate, dependencies, app, _verifier.package_names(candidate))
    assert (app / "node_modules/@ai-platform/sdk-web").resolve() == sdk
    assert (app / "node_modules/@ai-platform/sdk-web").resolve() != old_sdk


def test_workspace_names_cannot_escape_generated_dependency_overlay(tmp_path):
    package = tmp_path / "packages/bad"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"name":"@ai-platform/../../escape"}')
    with pytest.raises(_verifier.CandidateError, match="package name"):
        _verifier.package_names(tmp_path)


@pytest.mark.parametrize(
    ("module_name", "relative"),
    [
        ("candidate_test_escape", "services/runtime/src/runtime/wrong.py"),
        ("runtime.wrong", ".venv/lib/site-packages/runtime/wrong.py"),
        ("console_api.wrong", ".venv/lib/site-packages/console_api/wrong.py"),
        ("ai_contract.wrong", ".venv/lib/site-packages/ai_contract/wrong.py"),
    ],
)
def test_core_import_audit_fails_on_mutable_workspace_module(tmp_path, monkeypatch, module_name, relative):
    from types import ModuleType, SimpleNamespace

    candidate, dependencies = tmp_path / "source", tmp_path / "installed"
    candidate.mkdir()
    dependencies.mkdir()
    result = tmp_path / "audit.json"
    monkeypatch.setenv("CANDIDATE_SOURCE_ROOT", str(candidate))
    monkeypatch.setenv("CANDIDATE_DEPENDENCIES_ROOT", str(dependencies))
    monkeypatch.setenv("CANDIDATE_IMPORT_AUDIT", str(result))
    monkeypatch.setenv("CANDIDATE_FIRST_PARTY_NAMESPACES", json.dumps(["runtime", "console_api", "ai_contract"]))
    module = ModuleType(module_name)
    module.__file__ = str(dependencies / relative)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    namespace = {}
    exec(compile(_verifier.PYTEST_GUARD, "<candidate-origin-guard-test>", "exec"), namespace)  # noqa: S102 -- test only the fixed audit source
    session = SimpleNamespace(exitstatus=0)
    namespace["pytest_sessionfinish"](session, 0)
    assert session.exitstatus == 1
    assert result.exists() and module_name in json.loads(result.read_text())["escaped_workspace_sources"]


def test_verifier_source_must_match_fixed_candidate_before_execution(tmp_path):
    from argparse import Namespace

    source = archive(tmp_path, [("scripts/verify_r2_candidate.py", tarfile.REGTYPE, b"changed tool")])
    fixed = manifest(source, {"scripts/verify_r2_candidate.py": b"changed tool"})
    path = tmp_path / "fixed.json"
    path.write_text(json.dumps(fixed))
    with pytest.raises(_verifier.CandidateError, match="tool differs"):
        _verifier.verify(
            Namespace(manifest=path, archive=source, dependencies_root=tmp_path, output_report=tmp_path / "unused.json", verify_only=True)
        )


@pytest.mark.parametrize("name", ["/".join(["deep"] * 65), "long" * 1025])
def test_path_depth_and_length_are_bounded_before_filesystem_writes(name):
    with pytest.raises(_verifier.CandidateError, match="depth or length"):
        _verifier.safe_name(name)


def test_relative_report_audit_and_graph_paths_remain_in_invoking_cwd(tmp_path, monkeypatch):
    """Child cwd changes must not reinterpret the requested external evidence path."""
    import re
    from argparse import Namespace

    invoking = tmp_path / "invoking"
    invoking.mkdir()
    monkeypatch.chdir(invoking)
    files = {
        "scripts/verify_r2_candidate.py": Path(_verifier.__file__).read_bytes(),
        "services/runtime/src/runtime/__init__.py": b"",
        "services/console-api/src/console_api/__init__.py": b"",
        "packages/contract/src/ai_contract/__init__.py": b"",
        "apps/console-web/vite.config.ts": b"export default {};",
    }
    files.update({name: b"" for name in _verifier.CORE_TESTS})
    source = archive(invoking, [(name, tarfile.REGTYPE, value) for name, value in files.items()])
    fixed = manifest(source, files)
    (invoking / "fixed.json").write_text(json.dumps(fixed))
    dependencies = invoking / "dependencies"
    python = dependencies / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    expected_logs = invoking / "evidence/result.logs"
    real_run = _verifier.run_command
    observed = {}

    def command(argv, cwd, env, log, **kwargs):
        assert log.is_absolute() and log.is_relative_to(expected_logs)
        if "pytest" in argv:
            audit = Path(env["CANDIDATE_IMPORT_AUDIT"])
            assert audit.is_absolute() and audit == expected_logs / "core-import-audit.json"
            assert not audit.is_relative_to(cwd)
            # Actually write from the extracted candidate cwd, just as the
            # sessionfinish hook does. This reproduced the original failure.
            result = real_run(
                [
                    sys.executable,
                    "-c",
                    "import os,pathlib;pathlib.Path(os.environ['CANDIDATE_IMPORT_AUDIT']).write_text("
                    '\'{"candidate_modules":{},"escaped_workspace_sources":{}}\')',
                ],
                cwd,
                env,
                log,
            )
            observed["audit"] = audit
            return result
        log.write_text("unit path-planning stage only")
        return {"exit_code": 0, "log": str(log)}

    def builds(candidate, installed, env, logs, results):
        assert installed == dependencies
        assert logs.is_absolute() and logs == expected_logs
        graph = logs / "console-web-module-graph.json"
        package = candidate / "apps/console-web"
        config = _verifier.build_config(package, candidate, installed, graph)
        encoded = re.search(r'fs.writeFileSync\(("[^"]+")', config.read_text())
        assert encoded
        child_target = Path(json.loads(encoded.group(1)))
        assert child_target == graph and child_target.is_absolute() and not child_target.is_relative_to(candidate)
        real_run(
            [sys.executable, "-c", "import pathlib,sys;pathlib.Path(sys.argv[1]).write_text('[]')", str(child_target)],
            package,
            env,
            logs / "graph-child.log",
        )
        observed["graph"] = graph

    monkeypatch.setattr(_verifier, "run_command", command)
    monkeypatch.setattr(_verifier, "build_all", builds)
    result = _verifier.verify(
        Namespace(
            archive=Path("source.tar.gz"),
            manifest=Path("fixed.json"),
            dependencies_root=Path("dependencies"),
            output_report=Path("evidence/result.json"),
            skip_build=False,
            core_only=False,
            verify_only=False,
        )
    )
    assert result["status"] == "PASS", result
    assert result["temporary_resources_removed"] is True
    assert (invoking / "evidence/result.json").exists()
    assert observed["audit"].exists() and observed["graph"].exists()
