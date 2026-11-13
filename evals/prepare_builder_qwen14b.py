"""Prepare the one explicitly approved second public candidate. No inference."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REVISION = "b466e1f8c07172155743e8e1307507d8a4f91fbd"
MODEL = "Qwen/Qwen2.5-14B-Instruct-GGUF"
FILES = {
    "qwen2.5-14b-instruct-q4_k_m-00001-of-00003.gguf": (3991999872, "a09ea5e7b1eafb1b30b241726c3cc3c905c96f14ad41e246ffa5f44e53904f68"),
    "qwen2.5-14b-instruct-q4_k_m-00002-of-00003.gguf": (3989373504, "21b9457d079680d284e90ef69607c4b2d8ef64a09d4729cb7b5e1357bdba41ae"),
    "qwen2.5-14b-instruct-q4_k_m-00003-of-00003.gguf": (1006737120, "c8d37006760a387a35216e070e6664d7da927f10be8eb870fef2e3d4833d9976"),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    destination = ROOT / ".local/builder-models/qwen2.5-14b"
    destination.mkdir(parents=True, exist_ok=True)
    files = {"LICENSE": (11343, "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e"), **FILES}
    for name, (size, sha) in files.items():
        target = destination / name
        if target.exists():
            if target.stat().st_size == size and digest(target) == sha:
                print("VERIFIED_EXISTING", name, flush=True)
                continue
            raise RuntimeError("existing candidate invalid; refusing overwrite")
        partial = destination / (name + ".part")
        if partial.is_symlink():
            raise RuntimeError("unsafe partial artifact")
        subprocess.run(["/usr/bin/curl", "--fail", "--location", "--show-error", "--retry", "0",
            "--connect-timeout", "20", "--max-time", "10800", "--continue-at", "-", "--output", str(partial),
            f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}?download=true"], check=True)
        if partial.stat().st_size != size or digest(partial) != sha:
            raise RuntimeError("official artifact size/hash mismatch")
        if name == "LICENSE":
            data = partial.read_bytes()
            if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != "6634c8cc3133b3848ec74b9f275acaaa1ea618ab":
                raise RuntimeError("official license Git blob differs")
        partial.rename(target)
        target.chmod(0o400)
        print("VERIFIED_DOWNLOAD", name, size, sha, flush=True)
    original = json.loads((ROOT / "docs/models/rag-generative-model.json").read_text())
    engine = destination / "engine"
    if not engine.exists():
        shutil.copytree(ROOT / ".local/rag-models/generator/engine", engine)
    for name, row in original["files"].items():
        if name.startswith("engine/"):
            path = destination / name
            if path.stat().st_size != row["size"] or digest(path) != row["sha256"]:
                raise RuntimeError("original engine copy differs from immutable lock")
    print("CANDIDATE_READY", destination, flush=True)


if __name__ == "__main__":
    main()
