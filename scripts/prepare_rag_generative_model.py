"""Explicit official GGUF/llama.cpp download; default verifies local files offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _download(url: str, destination: Path, size: int, sha: str) -> None:
    curl = shutil.which("curl")
    if curl is None:
        raise RuntimeError("system curl required for explicit downloads")
    subprocess.run([curl, "--fail", "--location", "--silent", "--show-error", "--retry", "2",  # noqa: S603
                    "--proto", "=https", url, "--output", str(destination)], check=True)
    with destination.open("rb") as stream:
        if destination.stat().st_size != size or hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            raise RuntimeError("download digest mismatch")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / ".local/rag-models/generator")
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "services/runtime/src"))
    from runtime.rag.generative_model import public_manifest, verify_model

    spec = public_manifest()
    root = args.root.resolve()
    if args.download:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="rag-generative-prepare-") as temporary:
            work = Path(temporary)
            weight = spec["weight"]
            _download(f"https://huggingface.co/{spec['model_id']}/resolve/{spec['revision']}/{weight}",
                      work / weight, spec["files"][weight]["size"], spec["files"][weight]["sha256"])
            archive = work / "runtime.tar.gz"
            _download(spec["runtime_archive_url"], archive, spec["runtime_archive_size"], spec["runtime_archive_sha256"])
            engine = root / "engine"
            engine.mkdir(exist_ok=True)
            with tarfile.open(archive) as bundle:
                # Only exact locked leaf names are extracted; never tar paths or links.
                for name, expected in spec["files"].items():
                    if not name.startswith("engine/"):
                        continue
                    member_name = f"llama-{spec['runtime_release']}/{Path(name).name}"
                    member = bundle.getmember(member_name)
                    while member.issym():
                        member = bundle.getmember(f"llama-{spec['runtime_release']}/{member.linkname}")
                    if not member.isfile():
                        raise RuntimeError("invalid runtime member")
                    stream = bundle.extractfile(member)
                    if stream is None:
                        raise RuntimeError("missing runtime member")
                    raw = stream.read()
                    if len(raw) != expected["size"] or hashlib.sha256(raw).hexdigest() != expected["sha256"]:
                        raise RuntimeError("runtime member digest mismatch")
                    destination = root / name
                    destination.write_bytes(raw)
                    destination.chmod(0o755)
            shutil.move(str(work / weight), root / weight)
    os.environ["RUNTIME_RAG_GENERATIVE_ROOT"] = str(root)
    verify_model(spec["manifest_digest"])
    print(json.dumps({"status": "PASS", "manifest_digest": spec["manifest_digest"],
                      "network_download_requested": args.download,
                      "bytes": sum(item["size"] for item in spec["files"].values())}))


if __name__ == "__main__":
    main()
