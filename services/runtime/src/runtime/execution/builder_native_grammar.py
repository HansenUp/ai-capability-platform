"""Pinned local b10566 native schema compiler; no caller-selected executable/code.

Uses the same official libllama-common as the locked engine, not a Python grammar
approximation. The local wrapper never loads model weights or calls a network.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import tempfile
import time
from pathlib import Path

from runtime.execution import builder_model14_resource_v20 as resource
from runtime.execution.builder_model import source_root
from runtime.rag import generative_model as engine

DIGEST = "bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696"
MAX_SCHEMA_BYTES = 262144
MAX_GRAMMAR_BYTES = 1048576


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def manifest():
    spec = json.loads((source_root() / "docs/models/builder-native-grammar-b10566-v2.json").read_text())
    content = {key: value for key, value in spec.items() if key != "manifest_digest"}
    if spec.get("manifest_digest") != DIGEST or hashlib.sha256(canonical(content)).hexdigest() != DIGEST:
        raise ValueError("Native grammar compiler contract changed")
    return spec


def compiler_digest():
    return manifest()["manifest_digest"]


def verify():
    spec = manifest()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise ValueError("Native grammar compiler platform differs")
    root = Path(os.environ.get("RUNTIME_BUILDER_NATIVE_GRAMMAR_ROOT",
                               str(source_root() / ".local/builder-native-grammar/b10566-v2"))).resolve()
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Native grammar compiler unavailable")
    for name, record in spec["files"].items():
        path = root / name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Native grammar compiler asset unavailable")
        data = path.read_bytes()
        if len(data) != record["size"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError("Native grammar compiler asset changed")
    if spec["rpath_root"] != "@loader_path/engine":
        raise ValueError("Native compiler relative snapshot layout differs")
    if resource.manifest()["manifest_digest"] != spec["engine_manifest_digest"]:
        raise ValueError("Native compiler linked engine contract differs")
    # All transitive project dylibs are hash-checked. System C++/System remain OS libraries.
    for name, record in resource.manifest()["files"].items():
        if not name.startswith("engine/") or not name.endswith(".dylib"):
            continue
        path = resource.root() / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Native compiler linked library unavailable")
        data = path.read_bytes()
        if len(data) != record["size"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError("Native compiler linked library changed")
    return root / spec["executable"]


def _snapshot_file(source, destination, record, *, executable=False):
    if source.is_symlink() or not source.is_file():
        raise ValueError("Native compiler snapshot source unavailable")
    before = source.stat()
    data = source.read_bytes()
    after = source.stat()
    def identity(item):
        return item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns
    if (identity(before) != identity(after) or len(data) != record["size"]
            or hashlib.sha256(data).hexdigest() != record["sha256"]):
        raise ValueError("Native compiler snapshot source changed")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o700 if executable else 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    if destination.read_bytes() != data:
        raise ValueError("Native compiler private snapshot differs")


def snapshot(executable, directory):
    spec = manifest()
    target = Path(directory) / "actual_converter"
    _snapshot_file(executable, target, spec["files"][spec["executable"]], executable=True)
    for name, record in resource.manifest()["files"].items():
        if name.startswith("engine/") and name.endswith(".dylib"):
            _snapshot_file(resource.root() / name, Path(directory) / name, record)
    return target


def compile_schema(schema_text: str) -> str:
    if type(schema_text) is not str or not 0 < len(schema_text.encode()) <= MAX_SCHEMA_BYTES:
        raise ValueError("Native sampling schema size invalid")
    parsed = json.loads(schema_text)
    if type(parsed) is not dict:
        raise ValueError("Native sampling schema shape invalid")
    # No $ref may resolve to network or arbitrary files, including nested schema values.
    def references(value):
        if type(value) is dict:
            if "$ref" in value and (type(value["$ref"]) is not str or not value["$ref"].startswith("#/$defs/")):
                raise ValueError("External native grammar schema reference denied")
            for child in value.values():
                references(child)
        elif type(value) is list:
            for child in value:
                references(child)
    references(parsed)
    previous = getattr(engine._thread_state, "deadline", None)
    engine._thread_state.deadline = min(previous if previous is not None else float("inf"), time.monotonic() + 5)
    try:
        executable = verify()
        with tempfile.TemporaryDirectory(prefix="builder-native-grammar-") as directory:
            executable = snapshot(executable, directory)
            path = Path(directory) / "schema.json"
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(schema_text)
            result = engine._run([str(executable), str(path)],
                                 {"PATH": "/usr/bin:/bin", "HOME": directory, "TMPDIR": directory, "LC_ALL": "en_US.UTF-8"})
        if result.returncode or not result.stdout or len(result.stdout.encode()) > MAX_GRAMMAR_BYTES:
            raise ValueError("Native grammar compilation failed")
        return result.stdout
    finally:
        engine._thread_state.deadline = previous
