"""Actual filesystem/thread races for asset proofs; tiny controlled assets, no model.

The public manifest parser is independently covered by V4 tests; these fixtures
replace only the model metadata with tiny byte/hash records to exercise IO.
"""

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from runtime.rag import generative_model14_v4 as b


@pytest.fixture
def assets(tmp_path, monkeypatch):
    directory = tmp_path / "assets"
    directory.mkdir()
    (directory / "engine").mkdir()
    files = {}
    for name in ["engine/cli", "engine/tokenizer", "part1.gguf", "part2.gguf", "part3.gguf", "LICENSE"]:
        data = name.encode() + b"-verified-" * 400
        (directory / name).write_bytes(data)
        files[name] = {"size": len(data), "sha256": b.sha256(data.decode())}
    spec = {"manifest_digest": "a" * 64, "files": files, "purpose": "unitassetproof"}
    cfg = tmp_path / "cfg"
    manifest = cfg / "docs/models/rag-generative-qwen14b-v4.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps(spec))
    monkeypatch.setattr(b, "source_root", lambda: cfg)
    monkeypatch.setattr(b, "public_manifest", lambda: deepcopy(spec))
    monkeypatch.setenv(b.ROOT_ENV, str(directory))
    monkeypatch.setattr(b.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(b.platform, "machine", lambda: "arm64")
    b._VERIFIED_PROOFS.clear()
    original = b._hash_asset_bytes
    calls = []

    def counted(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(b, "_hash_asset_bytes", counted)
    yield directory, spec, manifest, calls, original
    b._VERIFIED_PROOFS.clear()


def test_first_full_hash_then_stat_only_cache_hit(assets):
    directory, spec, _, calls, _ = assets
    assert b.verify_model("a" * 64) == spec
    assert b.verify_model("a" * 64) == spec
    assert len(calls) == 1
    assert b.model_catalog()["available"] is True and len(calls) == 1
    with pytest.raises(b.engine.GenerativeModelError):
        b.verify_model("b" * 64)
    assert len(calls) == 1


def test_same_size_content_mutation_even_restored_mtime_never_uses_proof(assets):
    directory, _, _, calls, _ = assets
    b.verify_model("a" * 64)
    file = directory / "part1.gguf"
    before = file.stat()
    data = file.read_bytes()
    file.write_bytes(b"X" + data[1:])
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert file.stat().st_ctime_ns != before.st_ctime_ns
    with pytest.raises(b.engine.GenerativeModelError):
        b.verify_model("a" * 64)
    assert len(calls) == 2 and not b._VERIFIED_PROOFS


def test_same_bytes_replacement_inode_forces_full_hash(assets):
    directory, _, _, calls, _ = assets
    b.verify_model("a" * 64)
    file = directory / "part1.gguf"
    old = file.stat().st_ino
    replacement = directory / "replacement"
    replacement.write_bytes(file.read_bytes())
    replacement.replace(file)
    assert file.stat().st_ino != old
    b.verify_model("a" * 64)
    assert len(calls) == 2


@pytest.mark.parametrize("kind", ["file_symlink", "engine_symlink", "root_symlink", "extra_engine_file", "extra_engine_symlink"])
def test_every_hit_rechecks_paths_symlinks_and_engine_set(assets, monkeypatch, kind):
    directory, _, _, calls, _ = assets
    b.verify_model("a" * 64)
    if kind == "file_symlink":
        file = directory / "part1.gguf"
        target = directory / "replacement"
        target.write_bytes(file.read_bytes())
        file.unlink()
        file.symlink_to(target)
    elif kind == "engine_symlink":
        moved = directory / "engine-real"
        (directory / "engine").rename(moved)
        (directory / "engine").symlink_to(moved, target_is_directory=True)
    elif kind == "root_symlink":
        link = directory.parent / "alias"
        link.symlink_to(directory, target_is_directory=True)
        monkeypatch.setenv(b.ROOT_ENV, str(link))
    elif kind == "extra_engine_file":
        (directory / "engine/extra").write_bytes(b"unlocked")
    else:
        (directory / "engine/extra").symlink_to(directory / "missing")
    with pytest.raises(b.engine.GenerativeModelError):
        b.verify_model("a" * 64)
    assert len(calls) == 1


def test_new_root_with_same_bytes_must_verify_itself(assets, monkeypatch):
    directory, spec, _, calls, _ = assets
    b.verify_model("a" * 64)
    other = directory.parent / "other"
    (other / "engine").mkdir(parents=True)
    for name in spec["files"]:
        (other / name).write_bytes((directory / name).read_bytes())
    monkeypatch.setenv(b.ROOT_ENV, str(other))
    b.verify_model("a" * 64)
    assert len(calls) == 2


def test_manifest_identity_or_even_file_replace_requires_new_byte_proof(assets):
    _, spec, manifest, calls, _ = assets
    b.verify_model("a" * 64)
    replacement = manifest.with_suffix(".new")
    replacement.write_bytes(manifest.read_bytes())
    replacement.replace(manifest)
    b.verify_model("a" * 64)
    assert len(calls) == 2
    spec["manifest_digest"] = "b" * 64
    manifest.write_text(json.dumps(spec))
    with pytest.raises(b.engine.GenerativeModelError):
        b.verify_model("a" * 64)
    b.verify_model("b" * 64)
    assert len(calls) == 3


def test_valid_mutation_during_cache_hit_forces_full_sha(assets, monkeypatch):
    directory, _, _, calls, _ = assets
    b.verify_model("a" * 64)
    original = b._asset_state
    count = 0

    def raced(*args):
        nonlocal count
        state = original(*args)
        count += 1
        if count == 1:
            file = directory / "part1.gguf"
            file.write_bytes(file.read_bytes())
        return state

    monkeypatch.setattr(b, "_asset_state", raced)
    b.verify_model("a" * 64)
    assert len(calls) == 2


def test_mutation_after_full_hash_cannot_publish_a_proof(assets, monkeypatch):
    directory, _, _, _, original = assets

    def raced(*args):
        original(*args)
        file = directory / "part3.gguf"
        file.write_bytes(file.read_bytes())

    monkeypatch.setattr(b, "_hash_asset_bytes", raced)
    with pytest.raises(b.engine.GenerativeModelError):
        b.verify_model("a" * 64)
    assert not b._VERIFIED_PROOFS


@pytest.mark.parametrize("kind", ["manifest", "root"])
def test_configuration_changes_while_full_verifying_fail_closed(assets, monkeypatch, kind):
    directory, spec, manifest, _, original = assets

    def raced(*args):
        original(*args)
        if kind == "manifest":
            spec["manifest_digest"] = "b" * 64
            manifest.write_text(json.dumps(spec))
        else:
            monkeypatch.setenv(b.ROOT_ENV, str(directory.parent / "changed"))

    monkeypatch.setattr(b, "_hash_asset_bytes", raced)
    with pytest.raises(b.engine.GenerativeModelError):
        b.verify_model("a" * 64)
    assert not b._VERIFIED_PROOFS


def test_single_flight_concurrent_first_call_hashes_once(assets, monkeypatch):
    _, _, _, calls, original = assets
    entered, released = threading.Event(), threading.Event()

    def blocked(*args):
        calls.append(1)
        entered.set()
        assert released.wait(3)
        return original(*args)

    monkeypatch.setattr(b, "_hash_asset_bytes", blocked)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(b.verify_model, "a" * 64) for _ in range(3)]
        assert entered.wait(3)
        released.set()
        assert all(f.result(timeout=3)["manifest_digest"] == "a" * 64 for f in futures)
    assert len(calls) == 1


def test_native_snapshot_still_hashes_every_byte_after_warm_proof(assets):
    directory, spec, _, calls, _ = assets
    b.verify_model("a" * 64)
    file = directory / "part1.gguf"
    raw = file.read_bytes()
    file.write_bytes(b"X" + raw[1:])
    with pytest.raises(b.engine.GenerativeModelError):
        b.snapshot_model(directory, directory.parent / "snapshot", spec)
    assert len(calls) == 1  # Snapshot does not consult or mutate verification cache.


def test_symlink_replacement_between_stat_and_open_never_reads_or_caches(assets, monkeypatch):
    directory, _, _, _, original = assets

    def raced(*args):
        file = directory / "part1.gguf"
        other = directory / "replacement"
        other.write_bytes(file.read_bytes())
        file.unlink()
        file.symlink_to(other)
        return original(*args)

    monkeypatch.setattr(b, "_hash_asset_bytes", raced)
    with pytest.raises(b.engine.GenerativeModelError):
        b.verify_model("a" * 64)
    assert not b._VERIFIED_PROOFS
