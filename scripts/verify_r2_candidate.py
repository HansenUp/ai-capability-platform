"""Offline reproduction of a fixed R2 candidate, never of mutable workspace sources.

Only installed Python/Node dependencies are reused. Archives are data: no commands
are read from manifests, no package installation or deployment is performed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any

MAX_FILES = 20000
MAX_BYTES = 512 * 1024 * 1024
MAX_FILE_BYTES = 128 * 1024 * 1024
CORE_TESTS = (
    "services/runtime/tests/test_r2_interactive_quality_evidence.py",
    "services/runtime/tests/test_r2_write_quality_evidence.py",
    "services/runtime/tests/test_r2_governed_replay_quality.py",
    "services/runtime/tests/test_r2_governed_replay_security.py",
    "services/console-api/tests/test_r2_governed_quality_gate.py",
    "services/runtime/tests/test_r2_standalone_local_generation.py",
    "services/runtime/tests/test_r2_draft_lifecycle.py",
    "services/runtime/tests/test_r2_draft_write_profile.py",
    "services/runtime/tests/test_r2_standalone_quality.py",
    "services/runtime/tests/test_r2_governed_draft_api.py",
    "services/runtime/tests/test_r2_governed_draft_security.py",
    "services/console-api/tests/test_r2_local_generation_gate.py",
    "services/runtime/tests/test_r2_quality_capture.py",
    "services/runtime/tests/test_r2_quality_datasets.py",
    "services/runtime/tests/test_r2_quality_provenance.py",
    "services/runtime/tests/test_r2_quality_regression.py",
    "services/runtime/tests/test_r2_quality_report.py",
    "services/runtime/tests/test_r2_quality_integration.py",
    "services/runtime/tests/test_r2_quality_reuse.py",
    "services/runtime/tests/test_r2_quality_reuse_api.py",
    "services/runtime/tests/test_r2_draft_real_execution.py",
    "services/runtime/tests/test_r2_isolated_draft_api.py",
    "services/runtime/tests/test_r2_tool_quality_evidence.py",
    "services/runtime/tests/test_r2_attachment_quality.py",
    "services/runtime/tests/test_f2_attachments.py",
    "services/runtime/tests/test_r2_isolated_quality_chain.py",
    "services/runtime/tests/test_r2_isolated_quality_security.py",
    "services/console-api/tests/test_r2_source_quality_gate.py",
    "services/runtime/tests/test_s7_run_api.py",
    "services/runtime/tests/test_s7_credentials.py",
    "services/runtime/tests/test_s7_review_fixes.py",
    "services/console-api/tests/test_r2_quality_gate.py",
    "services/console-api/tests/test_r2_quality_release.py",
    "services/runtime/tests/test_r2_model_versions.py",
    "services/runtime/tests/test_r2_model_boundaries.py",
    "services/runtime/tests/test_r2_model_scope.py",
    "services/runtime/tests/test_r2_publish_revision.py",
    "services/runtime/tests/test_r2_context_provenance.py",
    "services/runtime/tests/test_r2_resource_mounts.py",
    "services/runtime/tests/test_r2_resource_execution.py",
    "services/runtime/tests/test_r2_context_metering.py",
    "services/runtime/tests/test_r2_agent_concurrency.py",
    "services/runtime/tests/test_r2_output_schema.py",
    "services/runtime/tests/test_r2_context_budget_shared.py",
    "services/runtime/tests/test_s7_state.py",
    "services/runtime/tests/test_s12_create_ledger.py",
    "services/runtime/tests/test_f5_a2a.py",
    "services/runtime/tests/test_f11_evaluations.py",
    "services/console-api/tests/test_r2_console_resource_mounts.py",
    "services/console-api/tests/test_r2_console_integration.py",
    "services/console-api/tests/test_r2_console_publish_revision.py",
    "services/console-api/tests/test_r2_execution_constraints.py",
    "services/console-api/tests/test_console_closeout_authz.py",
    "services/console-api/tests/test_console_closeout_h.py",
    "services/console-api/tests/test_s10_assignments.py",
    "services/console-api/tests/test_r2_local_audit_snapshots.py",
    "services/runtime/tests/test_r2_local_run_metadata.py",
    "services/console-api/tests/test_r2_local_gaps_h.py",
    "services/runtime/tests/test_r2_local_context_binding.py",
    "services/runtime/tests/test_r2_run_inspector.py",
    "services/runtime/tests/test_r2_mainline_quality_context.py",
    "services/runtime/tests/test_r2_rag_ingestion.py",
    "services/runtime/tests/test_r2_rag_retrieval.py",
    "services/runtime/tests/test_r2_rag_quality.py",
    "services/runtime/tests/test_r2_rag_security.py",
    "services/runtime/tests/test_r2_rag_vectors.py",
    "services/runtime/tests/test_r2_rag_hybrid.py",
    "services/runtime/tests/test_r2_rag_search_quality.py",
    "services/runtime/tests/test_r2_rag_vector_migration.py",
    "services/runtime/tests/test_r2_rag_search_security.py",
    "services/runtime/tests/test_r2_rag_neural_models.py",
    "services/runtime/tests/test_r2_rag_neural_pipeline.py",
    "services/runtime/tests/test_r2_rag_neural_quality.py",
    "services/runtime/tests/test_r2_rag_neural_security.py",
    "services/runtime/tests/test_r2_rag_generative_models.py",
    "services/runtime/tests/test_r2_rag_generation.py",
    "services/runtime/tests/test_r2_rag_generation_metering.py",
    "services/runtime/tests/test_r2_rag_generation_quality.py",
    "services/runtime/tests/test_r2_rag_generation_security.py",
    "services/runtime/tests/test_r2_rag_semantic_models.py",
    "services/runtime/tests/test_r2_rag_faithfulness.py",
    "services/runtime/tests/test_r2_rag_faithfulness_contract.py",
    "services/runtime/tests/test_r2_rag_faithfulness_quality.py",
    "services/runtime/tests/test_r2_rag_faithfulness_security.py",
    "services/console-api/tests/test_r2_rag_faithfulness_gate.py",
    "services/console-api/tests/test_r2_rag_mount_bridge.py",
)


class CandidateError(ValueError):
    pass


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def safe_name(name: str) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise CandidateError("invalid archive path")
    path = PurePosixPath(name)
    if len(name.encode("utf-8")) > 4096 or len(path.parts) > 64:
        raise CandidateError("archive path exceeds depth or length limit")
    if path.is_absolute() or str(path) != name or any(part in {"", ".", ".."} for part in path.parts):
        raise CandidateError("non-canonical or escaping archive path")
    if re.match(r"^[A-Za-z]:", name) or any(part in {".git", ".venv", "node_modules"} for part in path.parts):
        raise CandidateError("archive must contain source files, not dependency or git directories")
    return path


def load_manifest(path: Path) -> dict[str, Any]:
    if path.stat().st_size > 16 * 1024 * 1024:
        raise CandidateError("manifest exceeds size limit")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        output: dict[str, Any] = {}
        for name, item in pairs:
            if name in output:
                raise CandidateError("duplicate JSON manifest key")
            output[name] = item
        return output

    value: dict[str, Any] = json.loads(path.read_text(), object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise CandidateError("manifest must be a JSON object")
    files = value.get("files")
    if not isinstance(files, dict) or not 1 <= len(files) <= MAX_FILES:
        raise CandidateError("manifest files must be a nonempty bounded mapping")
    for name, sha in files.items():
        safe_name(name)
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise CandidateError("manifest file hash must be lowercase SHA256")
    if not isinstance(value.get("archive_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", value["archive_sha256"]):
        raise CandidateError("manifest must bind archive_sha256")
    return value


def extract_verified(archive: Path, manifest: dict[str, Any], destination: Path) -> dict[str, Any]:
    """Write only regular files into a new private directory, never tar.extractall."""
    if not archive.is_file() or archive.stat().st_size > MAX_BYTES:
        raise CandidateError("archive must be a bounded regular file")
    if digest(archive) != manifest["archive_sha256"]:
        raise CandidateError("archive SHA256 differs from fixed manifest")
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    root = destination.resolve()
    expected = manifest["files"]
    seen: set[str] = set()
    total = 0
    count = 0
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            count += 1
            if count > MAX_FILES * 2:
                raise CandidateError("too many archive members")
            path = safe_name(member.name)
            if member.isdir():
                target = root.joinpath(*path.parts)
                target.mkdir(mode=0o700, parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise CandidateError("links, devices and special archive members are forbidden")
            if member.name in seen or member.name not in expected:
                raise CandidateError("duplicate or unmanifested archive member")
            if member.size < 0 or member.size > MAX_FILE_BYTES:
                raise CandidateError("archive member exceeds size limit")
            total += member.size
            if total > MAX_BYTES:
                raise CandidateError("archive exceeds total uncompressed size limit")
            target = root.joinpath(*path.parts)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not target.parent.resolve().is_relative_to(root):
                raise CandidateError("archive parent escaped private root")
            stream = source.extractfile(member)
            if stream is None:
                raise CandidateError("regular archive member has no data")
            sha = hashlib.sha256()
            copied = 0
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            with stream, os.fdopen(os.open(target, flags, 0o600), "wb") as output:
                while block := stream.read(1024 * 1024):
                    copied += len(block)
                    if copied > member.size:
                        raise CandidateError("archive member exceeds declared size")
                    sha.update(block)
                    output.write(block)
            if copied != member.size or sha.hexdigest() != expected[member.name]:
                raise CandidateError("candidate member SHA256 differs from manifest")
            os.chmod(target, 0o700 if member.mode & 0o111 else 0o600)
            seen.add(member.name)
    if seen != set(expected):
        raise CandidateError("archive is missing manifest files")
    return {"files": len(seen), "uncompressed_bytes": total, "archive_sha256": manifest["archive_sha256"]}


def source_paths(candidate: Path) -> list[Path]:
    result = [candidate]
    for family in ("services", "packages", "harness-adapters", "mcp-servers"):
        base = candidate / family
        if base.exists():
            result.extend(sorted(child / "src" for child in base.iterdir() if (child / "src").is_dir()))
    return result


def environment(candidate: Path, work: Path) -> dict[str, str]:
    # A whitelist deliberately excludes business credentials, external DB, Redis,
    # Vault, node-registration and production settings from the invoking shell.
    env = {name: os.environ[name] for name in ("PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT") if name in os.environ}
    temporary = work / "tmp"
    temporary.mkdir(exist_ok=True)
    env.update(
        PYTHONPATH=os.pathsep.join(map(str, source_paths(candidate))),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        TMPDIR=str(temporary),
        RUNTIME_ENV="dev",
        CONSOLE_ENV="dev",
        HARNESS="mock",
        AUTH_REQUIRED="false",
        TOOL_DISPATCH="local",
        MODEL_GATEWAY_URL="http://127.0.0.1:1",
        POLICY_URL="http://127.0.0.1:1",
        CAPABILITY_GATEWAY_URL="http://127.0.0.1:1",
        RUNTIME_ADMIN_URL="http://127.0.0.1:1",
        RUNTIME_ROLE="all",
        OTEL_SDK_DISABLED="true",
        RUNTIME_LOCAL_SCHEDULES="0",
        CONSOLE_LOCAL_RECOVERY_DRILL="0",
        RUNTIME_MIGRATE_ON_START="true",
        DATABASE_URL="sqlite+aiosqlite:///" + str(work / "probe-runtime.sqlite"),
        CONSOLE_DATABASE_URL="sqlite+aiosqlite:///" + str(work / "probe-console.sqlite"),
        WORKSPACE_DIR=str(work / "run-workspaces"),
    )
    return env


def run_command(command: list[str], cwd: Path, env: dict[str, str], log: Path, *, timeout: int = 600) -> dict[str, Any]:
    started = time.monotonic()
    with log.open("wb") as output:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)  # noqa: S603
        try:
            code = process.wait(timeout=timeout)
        except BaseException:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=10)
            raise
    if code != 0:
        raise CandidateError(f"candidate command failed (exit {code}); see {log}")
    return {"command": command, "cwd": str(cwd), "exit_code": code, "seconds": round(time.monotonic() - started, 3), "log": str(log)}


IMPORT_PROBE = r"""import importlib,json,pathlib,sys
root=pathlib.Path(sys.argv[1]).resolve()
result={}
for name in ('runtime','console_api','ai_contract'):
    module=importlib.import_module(name)
    location=pathlib.Path(module.__file__).resolve()
    assert location.is_relative_to(root), (name,str(location))
    result[name]=str(location)
print(json.dumps(result,indent=2))
"""

COLD_PROBE = r"""import asyncio,importlib,json,pathlib,sqlite3,sys
from alembic.script import ScriptDirectory
service,root=sys.argv[1],pathlib.Path(sys.argv[2]).resolve()
main=importlib.import_module('runtime.main' if service=='runtime' else 'console_api.main')
db=importlib.import_module('runtime.state.db' if service=='runtime' else 'console_api.db')
assert pathlib.Path(main.__file__).resolve().is_relative_to(root)
assert pathlib.Path(db.__file__).resolve().is_relative_to(root)
assert db.MIGRATIONS_DIR.resolve().is_relative_to(root)
expected=ScriptDirectory.from_config(db.alembic_config()).get_current_head()
async def start():
    await db.init_db()
    async with db.engine.connect() as connection:
        from sqlalchemy import text
        table='alembic_version' if service=='runtime' else 'alembic_version_console'
        revision=(await connection.execute(text('SELECT version_num FROM '+table))).scalar_one()
        assert revision==expected,(revision,expected)
    await db.engine.dispose()
    return revision
print(json.dumps({'service':service,'module':main.__file__,'migrations':str(db.MIGRATIONS_DIR),
                  'revision':asyncio.run(start()),'expected_head':expected},indent=2))
"""

PYTEST_GUARD = r"""import json,os,pathlib,sys
import pytest
ROOT=pathlib.Path(os.environ['CANDIDATE_SOURCE_ROOT']).resolve()
DEPENDENCIES=pathlib.Path(os.environ['CANDIDATE_DEPENDENCIES_ROOT']).resolve()
NAMESPACES=json.loads(os.environ['CANDIDATE_FIRST_PARTY_NAMESPACES'])
@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session,exitstatus):
    checked={}; escaped={}
    for name,module in tuple(sys.modules.items()):
        filename=getattr(module,'__file__',None)
        if not isinstance(filename,str): continue
        path=pathlib.Path(filename).resolve()
        if path.is_relative_to(ROOT): checked[name]=str(path)
        elif any(name==prefix or name.startswith(prefix+'.') for prefix in NAMESPACES):
            escaped[name]=str(path)
        elif (path.is_relative_to(DEPENDENCIES) and '.venv' not in path.relative_to(DEPENDENCIES).parts
              and 'node_modules' not in path.relative_to(DEPENDENCIES).parts):
            escaped[name]=str(path)
    output={'candidate_modules':checked,'escaped_workspace_sources':escaped}
    pathlib.Path(os.environ['CANDIDATE_IMPORT_AUDIT']).write_text(json.dumps(output,indent=2))
    if escaped:
        session.exitstatus=1
        print('ERROR: mutable workspace source imported',escaped)
"""


def package_names(candidate: Path) -> dict[str, Path]:
    names = {}
    for family in ("apps", "packages"):
        base = candidate / family
        if base.exists():
            for child in base.iterdir():
                package = child / "package.json"
                if package.is_file():
                    name = json.loads(package.read_text()).get("name")
                    if isinstance(name, str):
                        if not re.fullmatch(r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+", name) or any(
                            part in {".", ".."} for part in name.split("/")
                        ):
                            raise CandidateError("invalid workspace package name")
                        if name in names:
                            raise CandidateError("duplicate workspace package name")
                        names[name] = child
    return names


def overlay_dependencies(candidate: Path, dependencies: Path, package: Path, names: dict[str, Path]) -> None:
    relative = package.relative_to(candidate)
    original = dependencies / relative / "node_modules"
    target = package / "node_modules"
    target.mkdir(exist_ok=False)
    if not original.is_dir():
        raise CandidateError(f"installed dependency directory unavailable: {original}")
    for entry in original.iterdir():
        if entry.name.startswith("@") and entry.is_dir():
            scope = target / entry.name
            scope.mkdir()
            for item in entry.iterdir():
                name = entry.name + "/" + item.name
                location = names.get(name, item.resolve())
                if name.startswith("@ai-platform/") and name not in names:
                    raise CandidateError("workspace dependency is absent from candidate")
                (scope / item.name).symlink_to(location, target_is_directory=location.is_dir())
        else:
            location = names.get(entry.name, entry.resolve())
            (target / entry.name).symlink_to(location, target_is_directory=location.is_dir())
    # Explicit links override any installation whose workspace package topology differs.
    for name, location in names.items():
        if name.startswith("@ai-platform/"):
            dest = target.joinpath(*name.split("/"))
            dest.parent.mkdir(exist_ok=True)
            if not dest.exists() and not dest.is_symlink():
                dest.symlink_to(location, target_is_directory=True)


def build_config(package: Path, candidate: Path, dependencies: Path, graph: Path) -> Path:
    original = package / "vite.config.ts"
    config = package / "vite.candidate-reproduction.mjs"
    config.write_text(
        "import base from " + json.dumps(str(original)) + ";\n"
        "import fs from 'node:fs';import path from 'node:path';\n"
        "const root=" + json.dumps(str(candidate.resolve())) + ";const deps=" + json.dumps(str(dependencies.resolve())) + ";\n"
        "const seen=new Set();const audit={name:'candidate-source-origin-audit',enforce:'pre',"
        "moduleParsed(info){let id=info.id.split('?')[0];if(!path.isAbsolute(id))return;"
        "try{id=fs.realpathSync(id);}catch{};const own=id===root||id.startsWith(root+path.sep);"
        "const installed=id.startsWith(deps+path.sep)&&id.split(path.sep).includes('node_modules');"
        "if(!own&&id.includes('/node_modules/@ai-platform/'))throw new Error('workspace package escaped candidate: '+id);"
        "if(!own&&!installed)throw new Error('source escaped candidate: '+id);seen.add(id);},"
        "closeBundle(){fs.writeFileSync(" + json.dumps(str(graph)) + ",JSON.stringify([...seen].sort(),null,2));}};\n"
        "export default {...base,plugins:[...(base.plugins||[]),audit]};\n"
    )
    return config


RESOLUTION_PROBE = r"""import fs from 'node:fs';import path from 'node:path';import {createRequire} from 'node:module';
const [source,project,dependency]=process.argv.slice(1);const require=createRequire(path.join(dependency,'package.json'));
const ts=require('typescript');const config=ts.readConfigFile(project,ts.sys.readFile).config;
const parsed=ts.parseJsonConfigFileContent(config,ts.sys,path.dirname(project));const result={};
for(const name of ['@ai-platform/sdk-web','@ai-platform/sdk-web/run-client']){
 const item=ts.resolveModuleName(name,path.join(path.dirname(project),'src/main.ts'),parsed.options,ts.sys).resolvedModule;
 if(!item)throw new Error('candidate SDK could not be resolved');const real=fs.realpathSync(item.resolvedFileName);
 if(!real.startsWith(path.join(source,'packages/sdk-web')+path.sep))throw new Error('SDK source escaped candidate: '+real);
 result[name]=real;
}console.log(JSON.stringify(result,null,2));
"""


def build_all(candidate: Path, dependencies: Path, env: dict[str, str], logs: Path, results: dict[str, Any]) -> None:
    node = shutil.which("node", path=env.get("PATH"))
    if node is None:
        raise CandidateError("existing Node binary unavailable")
    lock = candidate / "pnpm-lock.yaml"
    if not lock.is_file() or digest(lock) != digest(dependencies / "pnpm-lock.yaml"):
        raise CandidateError("candidate dependency lock differs from installed workspace lock")
    results["dependency_lock_sha256"] = digest(lock)
    names = package_names(candidate)
    packages = [candidate / "packages/sdk-web", candidate / "apps/console-web", candidate / "apps/portal-web"]
    for package in packages:
        overlay_dependencies(candidate, dependencies, package, names)
    results["builds"] = {}
    for package in packages:
        label = package.name
        installed = dependencies / package.relative_to(candidate)
        if label != "sdk-web":
            tsconfig = package / "tsconfig.candidate-reproduction.json"
            tsconfig.write_text(
                json.dumps(
                    {
                        "extends": "./tsconfig.json",
                        "compilerOptions": {
                            "paths": {
                                "@ai-platform/sdk-web": ["../../packages/sdk-web/src/index.d.ts"],
                                "@ai-platform/sdk-web/*": ["../../packages/sdk-web/src/*"],
                            }
                        },
                    },
                    indent=2,
                )
            )
            results["builds"][label + "_sdk_resolution"] = run_command(
                [node, "--input-type=module", "-e", RESOLUTION_PROBE, str(candidate), str(tsconfig), str(installed)],
                package,
                env,
                logs / (label + "-sdk-resolution.json"),
            )
            results["builds"][label + "_types"] = run_command(
                [node, str(installed / "node_modules/vue-tsc/bin/vue-tsc.js"), "--noEmit", "--project", str(tsconfig)],
                package,
                env,
                logs / (label + "-types.log"),
            )
        graph = logs / (label + "-module-graph.json")
        config = build_config(package, candidate, dependencies, graph)
        results["builds"][label] = run_command(
            [node, str(installed / "node_modules/vite/bin/vite.js"), "build", "--config", str(config)],
            package,
            env,
            logs / (label + "-build.log"),
        )
        modules = json.loads(graph.read_text())
        if not any(Path(module).is_relative_to(package.resolve()) for module in modules):
            raise CandidateError("build graph did not contain candidate package sources")
        results["builds"][label]["module_graph"] = str(graph)
        results["builds"][label]["module_count"] = len(modules)
        output = package / "dist"
        results["builds"][label]["outputs"] = {str(p.relative_to(output)): digest(p) for p in sorted(output.rglob("*")) if p.is_file()}


def verify(args: argparse.Namespace) -> dict[str, Any]:
    # Bind all paths to the invoking cwd before subprocesses change directory.
    # Audit plugins and Vite configs must never reinterpret relative log paths
    # inside the extracted candidate.
    args = argparse.Namespace(**vars(args))
    for name in ("archive", "manifest", "dependencies_root", "output_report"):
        setattr(args, name, getattr(args, name).expanduser().resolve())
    manifest = load_manifest(args.manifest)
    verifier_hash = digest(Path(__file__))
    frozen_verifier = manifest["files"].get("scripts/verify_r2_candidate.py")
    if frozen_verifier is not None and frozen_verifier != verifier_hash:
        raise CandidateError("verification tool differs from the fixed candidate")
    if frozen_verifier is None and not args.verify_only:
        raise CandidateError("full reproduction requires the verifier source in the fixed candidate")
    report: dict[str, Any] = {
        "status": "RUNNING",
        "archive": str(args.archive.resolve()),
        "manifest": str(args.manifest.resolve()),
        "manifest_sha256": digest(args.manifest),
        "scope": "fixed-candidate/offline-installed-dependencies",
        "verifier_sha256": verifier_hash,
        "verifier_bound_in_candidate": frozen_verifier is not None,
        "phases": {},
        "build_skipped": bool(args.skip_build or args.core_only or args.verify_only),
    }
    logs = args.output_report.with_suffix(".logs").resolve()
    logs.mkdir(parents=True, exist_ok=False)
    work: Path | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="r2-candidate-reproduce-") as temporary:
            work = Path(temporary).resolve()
            candidate = work / "source"
            report["temporary_root"] = str(work)
            report["phases"]["extract"] = extract_verified(args.archive, manifest, candidate)
            env = environment(candidate, work)
            model_root = getattr(args, "rag_model_root", None)
            if model_root is not None:
                model_root = Path(model_root).expanduser().resolve()
                if not model_root.is_dir():
                    raise CandidateError("explicit local RAG model root unavailable")
                env["RUNTIME_RAG_MODEL_ROOT"] = str(model_root)
                env["RUNTIME_RAG_REQUIRE_MODELS"] = "1"
                env["RUNTIME_RAG_NEURAL"] = "1"
                report["local_rag_model_root"] = str(model_root)
                report["local_rag_models_required"] = True
            generative_root = getattr(args, "rag_generative_root", None)
            if generative_root is not None:
                generative_root = Path(generative_root).expanduser().resolve()
                if not generative_root.is_dir():
                    raise CandidateError("explicit local generative model root unavailable")
                env["RUNTIME_RAG_GENERATIVE_ROOT"] = str(generative_root)
                env["RUNTIME_RAG_REQUIRE_GENERATIVE"] = "1"
                env["RUNTIME_RAG_GENERATIVE"] = "1"
                report["local_generative_model_root"] = str(generative_root)
                report["local_generative_model_required"] = True
            semantic_root = getattr(args, "rag_semantic_root", None)
            if semantic_root is not None:
                semantic_root = Path(semantic_root).expanduser().resolve()
                if not semantic_root.is_dir():
                    raise CandidateError("explicit local semantic evaluator root unavailable")
                env["RUNTIME_RAG_SEMANTIC_ROOT"] = str(semantic_root)
                env["RUNTIME_RAG_REQUIRE_SEMANTIC"] = "1"
                env["RUNTIME_RAG_FAITHFULNESS"] = "1"
                report["local_semantic_model_root"] = str(semantic_root)
                report["local_semantic_model_required"] = True
            dependencies = args.dependencies_root.resolve()
            python = dependencies / ".venv/bin/python"
            if not python.is_file():
                raise CandidateError("existing Python virtualenv unavailable")
            report["python_executable"] = str(python)
            report["pythonpath"] = source_paths(candidate)
            report["pythonpath"] = list(map(str, report["pythonpath"]))
            inventory = (
                "import importlib.metadata,json,sys;print(json.dumps({'python':sys.version,"
                "'packages':dict(sorted((d.metadata.get('Name','unknown'),d.version) "
                "for d in importlib.metadata.distributions()))},indent=2))"
            )
            report["phases"]["dependencies"] = run_command(
                [str(python), "-c", inventory],
                candidate,
                env,
                logs / "python-dependencies.json",
            )
            report["phases"]["imports"] = run_command(
                [str(python), "-c", IMPORT_PROBE, str(candidate)], candidate, env, logs / "import-origins.json"
            )
            if not args.verify_only:
                if not args.core_only:
                    report["phases"]["cold_start"] = {}
                    for service in ("runtime", "console-api"):
                        db = work / (service + "-cli.sqlite")
                        report["phases"]["cold_start"][service + "_migration"] = run_command(
                            [
                                str(python),
                                "-m",
                                "alembic",
                                "-c",
                                str(candidate / "services" / service / "alembic.ini"),
                                "-x",
                                "db_url=sqlite+aiosqlite:///" + str(db),
                                "upgrade",
                                "head",
                            ],
                            candidate,
                            env,
                            logs / (service + "-migration.log"),
                        )
                        report["phases"]["cold_start"][service + "_init_db"] = run_command(
                            [str(python), "-c", COLD_PROBE, "runtime" if service == "runtime" else "console", str(candidate)],
                            candidate,
                            env,
                            logs / (service + "-init-db.json"),
                        )
                for test in CORE_TESTS:
                    if not (candidate / test).is_file():
                        raise CandidateError("fixed candidate is missing a required core test: " + test)
                support = work / "support"
                support.mkdir()
                (support / "candidate_origin_guard.py").write_text(PYTEST_GUARD)
                namespaces = {"runtime", "console_api", "ai_contract"}
                for source in source_paths(candidate)[1:]:
                    namespaces.update(path.name for path in source.iterdir() if path.is_dir() and (path / "__init__.py").is_file())
                core_env = dict(
                    env,
                    PYTHONPATH=str(support) + os.pathsep + env["PYTHONPATH"],
                    CANDIDATE_SOURCE_ROOT=str(candidate),
                    CANDIDATE_DEPENDENCIES_ROOT=str(dependencies),
                    CANDIDATE_IMPORT_AUDIT=str(logs / "core-import-audit.json"),
                    CANDIDATE_FIRST_PARTY_NAMESPACES=json.dumps(sorted(namespaces)),
                )
                report["phases"]["core_tests"] = run_command(
                    [
                        str(python),
                        "-m",
                        "pytest",
                        "-p",
                        "pytest_asyncio.plugin",
                        "-p",
                        "candidate_origin_guard",
                        "-p",
                        "no:cacheprovider",
                        *CORE_TESTS,
                        "-q",
                        "--basetemp",
                        str(work / "pytest-temp"),
                    ],
                    candidate,
                    core_env,
                    logs / "core-tests.log",
                    timeout=1200,
                )
                audit = json.loads((logs / "core-import-audit.json").read_text())
                if audit["escaped_workspace_sources"]:
                    raise CandidateError("core tests imported mutable workspace sources")
                report["phases"]["core_tests"]["candidate_module_count"] = len(audit["candidate_modules"])
                if not args.skip_build and not args.core_only:
                    build_all(candidate, dependencies, env, logs, report["phases"])
            # Revalidate every original file after tests/builds: generated overlays
            # are extra files, never a license to modify fixed source silently.
            for name, sha in manifest["files"].items():
                if digest(candidate / name) != sha:
                    raise CandidateError("verification changed a fixed candidate source: " + name)
            report["source_hashes_unchanged"] = True
            report["status"] = "PASS"
    except Exception as exc:
        report.update(status="FAIL", error=f"{type(exc).__name__}: {exc}")
    finally:
        report["temporary_resources_removed"] = work is None or not work.exists()
        args.output_report.parent.mkdir(parents=True, exist_ok=True)
        args.output_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--dependencies-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-report", type=Path, required=True)
    parser.add_argument(
        "--rag-model-root", type=Path, help="Explicit retained pretrained weights; offline hash-verified by candidate model lock"
    )
    parser.add_argument("--rag-generative-root", type=Path, help="Explicit retained GGUF and runtime; candidate lock verifies all files")
    parser.add_argument("--rag-semantic-root", type=Path, help="Explicit retained offline NLI weights; candidate lock verifies files")
    parser.add_argument("--skip-build", action="store_true", help="Run extraction/import/cold-start/core tests only")
    parser.add_argument("--core-only", action="store_true", help="Run extraction/import/core tests; skip cold starts and builds")
    parser.add_argument("--verify-only", action="store_true", help="Only validate archive/source hashes and candidate import origins")
    args = parser.parse_args()
    result = verify(args)
    print(json.dumps({key: result[key] for key in ("status", "temporary_resources_removed")}, ensure_ascii=False))
    raise SystemExit(0 if result["status"] == "PASS" else 1)


if __name__ == "__main__":
    main()
