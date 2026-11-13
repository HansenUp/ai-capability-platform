"""Real SIGKILL recovery drill; only fresh local SQLite and an owned Redis container.

Run with .venv/bin/python scripts/verify_r2_isolated_recovery.py --output /tmp/r2-recovery.json.
No shared service configuration is inherited by the child Runtime processes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "redis:7-alpine"


def command(*args: str) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()  # noqa: S603


def wait_for(predicate, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise TimeoutError("isolated drill condition timed out")


def validate_child_scope(directory: Path, redis_url: str, issuer: str) -> None:
    root = Path(tempfile.gettempdir()).resolve()
    directory = directory.resolve()
    if directory.parent != root or not directory.name.startswith("r2-isolated-recovery-"):
        raise ValueError("child requires its own private temporary drill directory")
    scope = json.loads((directory / "scope.json").read_text())
    if scope != {"redis_url": redis_url, "issuer": issuer}:
        raise ValueError("child endpoints differ from parent-owned scope")
    for value, scheme in ((redis_url, "redis"), (issuer, "http")):
        parsed = urlsplit(value)
        if parsed.scheme != scheme or parsed.hostname != "127.0.0.1" or not parsed.port or parsed.username or parsed.password:
            raise ValueError("only loopback endpoints without credentials are allowed")


def configure(directory: Path, redis_url: str, issuer: str, node: str) -> None:
    validate_child_scope(directory, redis_url, issuer)
    # Deliberately discard inherited integration credentials/configuration.
    keep = {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "TMPDIR", "VIRTUAL_ENV", "SYSTEMROOT"}}
    os.environ.clear()
    os.environ.update(keep)
    os.environ.update(
        DATABASE_URL=f"sqlite+aiosqlite:///{directory}/runtime.db",
        WORKSPACE_DIR=str(directory / "workspaces"),
        RUNTIME_ENV="dev",
        RUNTIME_ROLE="worker",
        RUNTIME_MIGRATE_ON_START="false",
        HARNESS="mock",
        REDIS_URL=redis_url,
        AUTH_REQUIRED="true",
        JWKS_URL=issuer + "/certs",
        JWT_ISSUER=issuer,
        JWT_AUDIENCE="ai-runtime",
        TOOL_DISPATCH="local",
        NODE_ID=node,
        NODE_AGENT_ENABLED="false",
        OTEL_SDK_DISABLED="true",
        CAPABILITY_GATEWAY_URL=issuer,
        POLICY_URL=issuer,
        EGRESS_ALLOWLIST=issuer,
        LEASE_TTL_S="3",
        HEARTBEAT_S="0.5",
        CLAIM_IDLE_S="3",
        CLAIM_INTERVAL_S="0.5",
        REAPER_S="0.5",
        WORKER_CONCURRENCY="1",
    )


def install_fixture(directory: Path, node: str) -> None:
    from ai_contract import RiskLevel, ToolSpec
    from runtime.assemble.assembler import LOCAL_TOOLS
    from runtime.guard import gate
    from runtime.harness import registry
    from runtime.harness.mock import MockHarness
    from runtime.loop import toolbroker

    sys.path.insert(0, str(ROOT / "services/runtime/tests"))
    import runtime_policy_stub

    gate.set_policy_transport_for_tests(runtime_policy_stub.transport())
    LOCAL_TOOLS["synthetic.write"] = ToolSpec(
        name="synthetic.write",
        description="isolated local effect only",
        risk_level=RiskLevel.WRITE_LOW,
        requires_idempotency_key=True,
        input_schema={"type": "object"},
    )

    class Scenario(MockHarness):
        async def run_turn(self, session, turn, tools, skills, hooks):
            if node == "drill-a" and any(row.get("role") == "tool" for row in turn.messages):
                (directory / "kill-ready").write_text(str(os.getpid()))
                await asyncio.Event().wait()
            async for event in super().run_turn(session, turn, tools, skills, hooks):
                yield event

    registry.register("mock", Scenario())
    original = toolbroker.execute_tool

    async def execute(tool, tool_input, dry_run=False, rc=None, call_id=None, idempotency_key=None):
        if tool.name != "synthetic.write":
            return await original(tool, tool_input, dry_run, rc, call_id, idempotency_key)
        assert not dry_run and idempotency_key
        with sqlite3.connect(directory / "effects.db") as connection:
            connection.execute("INSERT INTO attempts(operation_id) VALUES (?)", (idempotency_key,))
            connection.execute("INSERT OR IGNORE INTO effects(operation_id) VALUES (?)", (idempotency_key,))
        return {"synthetic": True, "operation_id": idempotency_key}

    toolbroker.execute_tool = execute


async def child(args):
    directory = Path(args.directory)
    configure(directory, args.redis_url, args.issuer, args.child)
    from runtime.api.auth import verify_jwt
    from runtime.state import db

    claims = await verify_jwt((directory / "token").read_text())
    assert claims["sub"] == "drill-user" and claims["tenant"] == "default"
    (directory / (args.child + ".jwt-verified")).write_text("RS256 verified via loopback JWKS")
    if args.child == "seed":
        from runtime.loop.runner import create_run
        from runtime.worker.queue import enqueue

        assert not (directory / "runtime.db").exists()
        async with db.engine.begin() as connection:
            await connection.run_sync(db.Base.metadata.create_all)
        with sqlite3.connect(directory / "effects.db") as connection:
            connection.execute("CREATE TABLE attempts(operation_id TEXT)")
            connection.execute("CREATE TABLE effects(operation_id TEXT PRIMARY KEY)")
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(
                agent_id="r2-isolated-drill",
                version="1",
                status="published",
                system_prompt="Synthetic only",
                config={"tools": ["synthetic.write"]},
            )
            session.add(agent)
            await session.commit()
            await session.refresh(agent)
        run_id = await create_run(
            agent,
            "drill-user",
            None,
            initial_messages=[{"role": "user", "content": "!tool synthetic.write {}"}],
            durable=True,
            credential=(directory / "token").read_text(),
        )
        await enqueue(run_id, "isolated-drill")
        (directory / "run-id").write_text(run_id)
        from runtime.worker.queue import get_queue

        await get_queue().close()
    else:
        install_fixture(directory, args.child)
        from runtime.worker.__main__ import main

        await main()
    await db.engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--child", choices=["seed", "drill-a", "drill-b"])
    parser.add_argument("--directory")
    parser.add_argument("--redis-url")
    parser.add_argument("--issuer")
    args = parser.parse_args()
    if args.child:
        asyncio.run(child(args))
        return
    if not args.output or args.output.exists():
        parser.error("--output must name a new result file")
    directory = Path(tempfile.mkdtemp(prefix="r2-isolated-recovery-"))
    os.chmod(directory, 0o700)
    container = None
    workers = []
    files = []
    server = None
    result = {"passed": False, "scope": "local-synthetic", "workspace": str(directory), "cleanup": {}}

    def interrupted(signum, frame):
        raise InterruptedError(f"parent received signal {signum}; cleaning owned resources")

    signal.signal(signal.SIGTERM, interrupted)
    try:
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        from jwt.algorithms import RSAAlgorithm

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key())) | {"kid": "drill", "alg": "RS256", "use": "sig"}

        jwks_fetches = []

        class JWKS(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/certs":
                    jwks_fetches.append(time.monotonic())
                self.send_response(200 if self.path == "/certs" else 404)
                self.end_headers()
                self.wfile.write(json.dumps({"keys": [jwk]} if self.path == "/certs" else {}).encode())

            def log_message(self, *unused):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), JWKS)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        issuer = f"http://127.0.0.1:{server.server_port}"
        token = jwt.encode(
            {
                "iss": issuer,
                "aud": "ai-runtime",
                "sub": "drill-user",
                "tenant": "default",
                "iat": int(time.time()),
                "exp": int(time.time()) + 300,
            },
            key,
            algorithm="RS256",
            headers={"kid": "drill"},
        )
        (directory / "token").write_text(token)
        name = "r2-drill-" + uuid.uuid4().hex
        container = command(
            "docker",
            "run",
            "-d",
            "--pull",
            "never",
            "--name",
            name,
            "--label",
            "ai-platform.r2-isolated-drill=" + name,
            "-p",
            "127.0.0.1::6379",
            IMAGE,
            "redis-server",
            "--save",
            "",
            "--appendonly",
            "no",
        )
        assert len(container) == 64 and all(c in "0123456789abcdef" for c in container)
        binding = json.loads(command("docker", "inspect", container))[0]["NetworkSettings"]["Ports"]["6379/tcp"][0]
        assert binding["HostIp"] == "127.0.0.1"
        redis_url = f"redis://127.0.0.1:{binding['HostPort']}/0"
        result["container_id"] = container
        (directory / "scope.json").write_text(json.dumps({"redis_url": redis_url, "issuer": issuer}))

        def start(role):
            log = (directory / (role + ".log")).open("w")
            files.append(log)
            process = subprocess.Popen(  # noqa: S603 — fixed executable and self-authored script only
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--child",
                    role,
                    "--directory",
                    str(directory),
                    "--redis-url",
                    redis_url,
                    "--issuer",
                    issuer,
                ],
                cwd=ROOT,
                stdout=log,
                stderr=log,
            )  # noqa: S603
            workers.append(process)
            return process

        seed = start("seed")
        assert seed.wait(timeout=30) == 0, "seed failed; inspect isolated log"
        a = start("drill-a")
        wait_for(lambda: (directory / "kill-ready").exists(), 30)
        assert (directory / "kill-ready").read_text() == str(a.pid)
        with sqlite3.connect(directory / "runtime.db") as connection:
            before = connection.execute("SELECT lease_owner, lease_epoch, last_seq FROM t_run").fetchone()
        assert before and before[0].startswith(f"drill-a:{a.pid}:") and before[1] == 1
        b = start("drill-b")
        killed_at = time.monotonic()
        a.send_signal(signal.SIGKILL)
        assert a.wait(timeout=5) == -signal.SIGKILL

        def completed():
            with sqlite3.connect(directory / "runtime.db") as connection:
                row = connection.execute("SELECT state,lease_epoch,last_seq FROM t_run").fetchone()
            return row if row and row[0] == "completed" else None

        after = wait_for(completed, 60)
        elapsed = time.monotonic() - killed_at
        with sqlite3.connect(directory / "runtime.db") as connection:
            seq = [row[0] for row in connection.execute("SELECT seq FROM t_run_event ORDER BY seq")]
            operations = connection.execute("SELECT status FROM t_tool_operation").fetchall()
        with sqlite3.connect(directory / "effects.db") as connection:
            attempts = connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
            effects = connection.execute("SELECT COUNT(*) FROM effects").fetchone()[0]
        assert after[1] > before[1] and seq == list(range(1, after[2] + 1))
        assert attempts == effects == 1 and operations == [("executed",)]
        assert b.poll() is None
        assert len(jwks_fetches) >= 3
        assert all((directory / (role + ".jwt-verified")).exists() for role in ("seed", "drill-a", "drill-b"))
        result.update(
            jwks_fetches=len(jwks_fetches),
            passed=True,
            run_id=(directory / "run-id").read_text(),
            killed_pid=a.pid,
            killed_returncode=a.returncode,
            takeover_worker_pid=b.pid,
            lease_before=list(before),
            final=list(after),
            recovery_seconds=round(elapsed, 3),
            event_seq=seq,
            tool_attempts=attempts,
            tool_effects=effects,
            operations=operations,
        )
    except (Exception, KeyboardInterrupt) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    finally:
        for process in workers:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        result["cleanup"]["worker_pids_exited"] = all(p.poll() is not None for p in workers)
        if container:
            try:
                command("docker", "rm", "-f", container)
                result["cleanup"]["owned_container_removed"] = True
            except Exception as error:
                result["cleanup"]["owned_container_removed"] = False
                result["cleanup"]["error"] = str(error)
                result["passed"] = False
        if server:
            server.shutdown()
            server.server_close()
        for file in files:
            file.close()
        database = directory / "runtime.db"
        if database.exists():
            with sqlite3.connect(database) as connection:
                if connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='t_run_credential'").fetchone():
                    connection.execute("DELETE FROM t_run_credential")
        (directory / "token").unlink(missing_ok=True)
        result["cleanup"]["token_removed"] = True
        result["evidence_retained"] = "temporary SQLite and worker logs; no JWT/private key"
        with args.output.open("x") as output:
            output.write(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
