"""Explicitly download or verify fixed public ONNX artifacts; never invoked by Runtime.

Uses system curl TLS verification, no Hub login/token, no remote Python or pickle.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / ".local/rag-models")
    parser.add_argument("--download", action="store_true", help="Explicit public network download of locked artifacts")
    args = parser.parse_args()
    curl = shutil.which("curl")
    if curl is None:
        raise RuntimeError("system curl is required for explicit downloads")
    lock = json.loads((ROOT / "docs/models/rag-neural-models.json").read_text())
    for kind in ["embedding", "reranker"]:
        spec = lock[kind]
        for name, expected in spec["files"].items():
            destination = args.root.resolve() / kind / name
            if not destination.resolve().is_relative_to(args.root.resolve()):
                raise ValueError("invalid locked model path")
            if destination.is_file() and not destination.is_symlink():
                if (
                    destination.stat().st_size == expected["size"]
                    and hashlib.sha256(destination.read_bytes()).hexdigest() == expected["sha256"]
                ):
                    continue
            if not args.download:
                raise RuntimeError("locked model unavailable; explicitly run --download: " + kind + "/" + name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(destination.name + ".part")
            url = "https://huggingface.co/" + spec["model_id"] + "/resolve/" + spec["revision"] + "/" + name
            try:
                subprocess.run(  # noqa: S603 -- checked-in lock, fixed HTTPS host, argument array without shell
                    [
                        curl,
                        "-fsSL",
                        "--retry",
                        "3",
                        "--connect-timeout",
                        "30",
                        "--max-time",
                        "600",
                        "--max-filesize",
                        str(expected["size"]),
                        url,
                        "-o",
                        str(temporary),
                    ],
                    check=True,
                )
                if temporary.stat().st_size != expected["size"] or hashlib.sha256(temporary.read_bytes()).hexdigest() != expected["sha256"]:
                    raise RuntimeError("locked model download integrity mismatch")
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
    os.environ["RUNTIME_RAG_MODEL_ROOT"] = str(args.root.resolve())
    sys.path.insert(0, str(ROOT / "services/runtime/src"))
    from runtime.rag.neural_models import model_catalog

    catalog = model_catalog()
    if not catalog["available"]:
        raise RuntimeError("artifacts downloaded but pinned local inference runtime unavailable")
    print(
        json.dumps(
            {
                "status": "PASS",
                "embedding": catalog["embedding"]["manifest_digest"],
                "reranker": catalog["reranker"]["manifest_digest"],
                "network_download_requested": args.download,
            }
        )
    )


if __name__ == "__main__":
    main()
