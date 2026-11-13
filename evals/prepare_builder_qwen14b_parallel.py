"""One coordinator, three distinct approved shards, no duplicate file writers."""
from datetime import datetime, timezone
import hashlib
import json
import shutil
import subprocess
import time

from prepare_builder_qwen14b import FILES, MODEL, REVISION, ROOT, digest

DEADLINE = datetime(2026, 11, 7, 21, 39, 12, tzinfo=timezone.utc).timestamp()
EVIDENCE = ROOT / "docs/evidence/h8-mainline-20261107/model"
DIRECTORY = ROOT / ".local/builder-models/qwen2.5-14b"
STATE = EVIDENCE / "qwen14b-download-state.json"


def state(status, completed, error=None):
    value = {"status": status, "model_id": MODEL, "revision": REVISION, "max_parallel_distinct_shards": 3,
        "observed_utc": datetime.now(timezone.utc).isoformat(), "deadline_utc": "2026-11-07T21:39:12Z",
        "earlier_job": {"handle": 93741, "terminal_exit": 130, "log": "qwen14b-download.log",
                        "reason": "Parent approved stopping sequential downloader to recover CDN per-connection slowdown; part1 preserved"},
        "verified_parts": sorted(completed), "license_verified": True,
        "parts": {name: {"expected_bytes": size, "sha256": sha,
            "completed_bytes": (DIRECTORY / name).stat().st_size if (DIRECTORY / name).exists() else 0,
            "partial_bytes": (DIRECTORY / (name + ".part")).stat().st_size if (DIRECTORY / (name + ".part")).exists() else 0}
            for name, (size, sha) in FILES.items()}}
    if error:
        value["error"] = error
    temporary = STATE.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(STATE)
    print(json.dumps({"status": status, "verified_parts": len(completed), "parts": value["parts"]}), flush=True)


def main():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    license_path = DIRECTORY / "LICENSE"
    if license_path.is_symlink() or license_path.stat().st_size != 11343 or digest(license_path) != "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e":
        raise RuntimeError("approved license not already verified")
    data = license_path.read_bytes()
    if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != "6634c8cc3133b3848ec74b9f275acaaa1ea618ab":
        raise RuntimeError("license Git blob differs")
    active, logs, completed = {}, [], set()
    try:
        for number, (name, (size, sha)) in enumerate(FILES.items(), 1):
            target, partial = DIRECTORY / name, DIRECTORY / (name + ".part")
            if target.is_symlink() or partial.is_symlink():
                raise RuntimeError("unsafe candidate shard")
            if target.exists():
                if target.stat().st_size != size or digest(target) != sha:
                    raise RuntimeError("existing shard invalid, refusing overwrite")
                completed.add(name)
                continue
            remaining = int(DEADLINE - time.time())
            if remaining <= 0:
                raise TimeoutError("original eight-hour deadline reached")
            log = (EVIDENCE / f"qwen14b-shard-{number}.log").open("ab")
            logs.append(log)
            active[name] = subprocess.Popen(["/usr/bin/curl", "--fail", "--location", "--show-error", "--retry", "0",
                "--connect-timeout", "20", "--max-time", str(min(10800, remaining)), "--continue-at", "-", "--output", str(partial),
                f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}?download=true"],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        previous = 0.0
        while active:
            if time.time() >= DEADLINE:
                raise TimeoutError("original eight-hour deadline reached")
            for name, process in list(active.items()):
                size, sha = FILES[name]
                partial = DIRECTORY / (name + ".part")
                if partial.exists() and partial.stat().st_size > size:
                    raise RuntimeError("partial shard exceeds approved official size")
                code = process.poll()
                if code is None:
                    continue
                if code:
                    raise RuntimeError(f"shard curl exited{code}: {name}")
                if partial.stat().st_size != size or digest(partial) != sha:
                    raise RuntimeError("shard official size/hash differs")
                partial.rename(DIRECTORY / name)
                (DIRECTORY / name).chmod(0o400)
                completed.add(name)
                del active[name]
                state("downloading_approved14b_parallel", completed)
            if time.monotonic() - previous >= 60:
                state("downloading_approved14b_parallel", completed)
                previous = time.monotonic()
            time.sleep(1)
        original = json.loads((ROOT / "docs/models/rag-generative-model.json").read_text())
        engine = DIRECTORY / "engine"
        if not engine.exists():
            shutil.copytree(ROOT / ".local/rag-models/generator/engine", engine)
        expected = {name: row for name, row in original["files"].items() if name.startswith("engine/")}
        for name, record in expected.items():
            path = DIRECTORY / name
            if path.is_symlink() or path.stat().st_size != record["size"] or digest(path) != record["sha256"]:
                raise RuntimeError("original engine copy differs from locked artifacts")
        if {"engine/" + p.name for p in engine.iterdir() if p.is_file()} != set(expected):
            raise RuntimeError("unlocked extra engine file")
        state("approved14b_all_shards_license_engine_verified", completed)
        print("CANDIDATE_READY", flush=True)
    except BaseException as exc:
        state("cancelled" if isinstance(exc, KeyboardInterrupt) else "failed", completed, type(exc).__name__ + ": " + str(exc))
        raise
    finally:
        for process in active.values():
            if process.poll() is None:
                process.kill()
            process.wait()
        for log in logs:
            log.close()


if __name__ == "__main__":
    main()
