"""G0 only: Cargo resolver behind a metadata-only sparse registry mirror.
No archive route exists; no cargo fetch/build/check/metadata/run is invoked.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "g0-evidence"
OUT.mkdir(exist_ok=True)
TOOLCHAIN = Path.home() / ".rustup/toolchains/stable-aarch64-apple-darwin/bin"

audit = []
metadata = {}
mutex = threading.Lock()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        path = self.path.split("?", 1)[0].lstrip("/")
        if path == "config.json":
            body = json.dumps({"dl": f"http://127.0.0.1:{self.server.server_port}/ARCHIVES_BLOCKED", "api": None}).encode()
        elif re.fullmatch(r"(?:1|2|3/[a-z0-9_-]|[a-z0-9_-]{2}/[a-z0-9_-]{2})/[a-z0-9_-]+", path):
            try:
                fetched = subprocess.run(["/usr/bin/curl", "-q", "--fail", "--silent", "--show-error", "--max-time", "30", "--max-filesize", "16777216", "--proto", "=https", "https://index.crates.io/" + path], capture_output=True, timeout=35)
                if fetched.returncode:
                    raise ValueError("official metadata TLS/HTTP fetch failed")
                body = fetched.stdout
                if len(body) > 16 * 1024 * 1024:
                    raise ValueError("metadata response limit")
                rows = [json.loads(line) for line in body.splitlines()]
                if any(row.get("name", "").lower() != path.split("/")[-1] for row in rows):
                    raise ValueError("index name mismatch")
                with mutex:
                    metadata[path.split("/")[-1]] = rows
                    audit.append({"path": path, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()})
            except Exception as exc:
                with mutex:
                    audit.append({"path": path, "error": type(exc).__name__})
                self.send_error(502, "metadata unavailable")
                return
        else:
            with mutex:
                audit.append({"blocked": path})
            self.send_error(403, "G0 forbids archives and all non-index resources")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with tempfile.TemporaryDirectory(prefix="f8-g0-") as directory:
        base = Path(directory)
        project = base / "project"
        (project / "src").mkdir(parents=True)
        shutil.copyfile(ROOT / "src-tauri/Cargo.toml", project / "Cargo.toml")
        (project / "src/main.rs").write_text("fn main() {}\n")
        cargo_home = base / "cargo-home"
        cargo_home.mkdir()
        config = f'''[source.crates-io]
replace-with = "g0-index"
[source.g0-index]
registry = "sparse+http://127.0.0.1:{server.server_port}/"
[net]
retry = 0
[http]
multiplexing = false
'''
        (cargo_home / "config.toml").write_text(config)
        env = {"PATH": str(TOOLCHAIN) + ":/usr/bin:/bin", "CARGO_HOME": str(cargo_home),
               "RUSTC": str(TOOLCHAIN / "rustc"), "CARGO_TERM_COLOR": "never"}
        command = [str(TOOLCHAIN / "cargo"), "generate-lockfile", "--manifest-path", str(project / "Cargo.toml")]
        result = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True, timeout=240)
        (OUT / "resolver.log").write_text(result.stdout + result.stderr)
        archives = list(cargo_home.rglob("*.crate"))
        artifacts = list(base.rglob("target"))
        summary = {"exit_code": result.returncode, "archive_count": len(archives), "target_directory_count": len(artifacts),
                   "command": "cargo generate-lockfile --manifest-path <temporary-project>/Cargo.toml",
                   "manifest_sha256": hashlib.sha256((project / "Cargo.toml").read_bytes()).hexdigest()}
        if result.returncode == 0:
            lock_path = project / "Cargo.lock"
            lock = tomllib.loads(lock_path.read_text())
            inventory = []
            for package in lock["package"]:
                if "source" not in package:
                    continue
                if package["source"] != "registry+https://github.com/rust-lang/crates.io-index":
                    raise ValueError("unexpected lock source")
                row = next(r for r in metadata[package["name"].lower()] if r["vers"] == package["version"])
                if row["cksum"] != package["checksum"]:
                    raise ValueError("checksum mismatch")
                inventory.append({"name": package["name"], "version": package["version"], "sha256": row["cksum"],
                    "source": package["source"], "download_url": f'https://static.crates.io/crates/{package["name"]}/{package["name"]}-{package["version"]}.crate',
                    "rust_version": row.get("rust_version"), "yanked": row.get("yanked"),
                    "dependencies": package.get("dependencies", []), "index_dependencies": row.get("deps", []),
                    "features": row.get("features", {}), "features2": row.get("features2", {})})
            assert not archives and not artifacts
            shutil.copyfile(lock_path, OUT / "Cargo.lock")
            (OUT / "download-inventory.json").write_text(json.dumps(inventory, indent=2))
            summary["registry_packages"] = len(inventory)
        (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
        print(json.dumps(summary), flush=True)
finally:
    server.shutdown()
    server.server_close()
    thread.join()
    (OUT / "index-audit.json").write_text(json.dumps(audit, indent=2))
