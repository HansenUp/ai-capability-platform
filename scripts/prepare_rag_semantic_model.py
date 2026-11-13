"""Explicit preparation of the immutable public NLI model; no flag means offline verify."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from runtime.rag.semantic_models import _root, public_manifest, verify_model


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Explicitly download fixed public artifacts using verified TLS")
    parser.add_argument("--model-root", type=Path)
    args = parser.parse_args()
    if args.model_root:
        os.environ["RUNTIME_RAG_SEMANTIC_ROOT"] = str(args.model_root.resolve())
    spec = public_manifest()
    if args.download:
        root = _root()
        root.mkdir(parents=True, exist_ok=True)
        for name, record in spec["files"].items():
            path = root / name
            if path.is_file() and path.stat().st_size == record["size"]:
                with path.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == record["sha256"]:
                        continue
            with tempfile.TemporaryDirectory(prefix="semantic-download-", dir=root) as temporary:
                target = Path(temporary) / "artifact"
                url = f"{spec['source']}/resolve/{spec['revision']}/{record['source_file']}"
                subprocess.run(["/usr/bin/curl", "-L", "--fail", "--retry", "3", "--connect-timeout", "30", "--max-time", "1800",  # noqa: S603 - explicit fixed public HTTPS artifacts, no shell
                                "--proto", "=https", "--tlsv1.2", "--output", str(target), url], check=True)  # noqa: S603,S607
                with target.open("rb") as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                if target.stat().st_size != record["size"] or actual != record["sha256"]:
                    raise ValueError("downloaded semantic artifact differs from fixed lock")
                target.replace(path)
    verified = verify_model(spec["manifest_digest"])
    print(json.dumps({"status": "PASS", "model_id": verified["model_id"], "manifest_digest": verified["manifest_digest"],
                      "files": len(verified["files"]), "bytes": sum(v["size"] for v in verified["files"].values()),
                      "offline_verification": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()
