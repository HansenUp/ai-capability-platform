"""Owner-authenticated, fixture-only original cancel nondelivery.

No production installation, DB mutation, model stub or fake Runtime response.
Owner independently verifies actual native CLI + single Run before signing arm;
this module verifies freshness/integrity, not the truth of a process witness.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import stat
import time
from collections.abc import Callable
from pathlib import Path

import httpx

LIMIT = 262144


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _secure(path: Path, mode: int) -> None:
    info = path.lstat()
    if path.is_symlink() or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != mode:
        raise ValueError("Invalid private fixture artifact")


def create_owner_directory(path: Path) -> None:
    if not path.is_absolute() or any(p.is_symlink() for p in [path, *path.parents]):
        raise ValueError("Invalid private fixture path")
    path.mkdir(mode=0o700)
    fd = os.open(path / "secret", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(secrets.token_bytes(32))


def signed_command(directory: Path, payload: dict, destination: Path) -> None:
    """Owner helper; never print or return the secret. One immutable command file."""
    _secure(directory, 0o700)
    _secure(directory / "secret", 0o600)
    secret = (directory / "secret").read_bytes()
    if len(secret) != 32 or destination.parent != directory:
        raise ValueError("Invalid owner command destination")
    raw = canonical({"payload": payload, "hmac": hmac.new(secret, canonical(payload), hashlib.sha256).hexdigest()})
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)


class FaultGate:
    def __init__(self, directory: Path, *, fixture_opt_in: bool):
        if fixture_opt_in is not True:
            raise ValueError("Explicit fixture opt-in required")
        _secure(directory, 0o700)
        _secure(directory / "secret", 0o600)
        self.directory = directory
        self._secret = (directory / "secret").read_bytes()
        if len(self._secret) != 32:
            raise ValueError("Invalid owner key")
        self._seen: set[str] = set()
        self._ever_armed = False
        self._expires_at: float | None = None
        self._binding: tuple[str, str] | None = None
        self.events: list[dict] = []

    def command(self, path: Path) -> dict:
        _secure(self.directory, 0o700)
        if path.parent != self.directory:
            raise ValueError("Command outside private directory")
        _secure(path, 0o600)
        if path.stat().st_size > 8192:
            raise ValueError("Owner command too large")
        envelope = json.loads(path.read_bytes())
        if type(envelope) is not dict or set(envelope) != {"payload", "hmac"}:
            raise ValueError("Invalid owner command")
        p = envelope["payload"]
        signature = envelope["hmac"]
        if (
            type(p) is not dict
            or type(signature) is not str
            or not hmac.compare_digest(signature, hmac.new(self._secret, canonical(p), hashlib.sha256).hexdigest())
        ):
            raise ValueError("Invalid owner authorization")
        if set(p) != {"action", "nonce", "issued_at", "binding"} or p["action"] not in {"arm", "disarm", "read"}:
            raise ValueError("Invalid owner action")
        if type(p["nonce"]) is not str or len(p["nonce"]) != 32 or p["nonce"] in self._seen:
            raise ValueError("Owner command replay")
        if type(p["issued_at"]) not in {float, int} or not 0 <= time.time() - p["issued_at"] <= 5:
            raise ValueError("Stale owner command")
        if p["action"] == "arm":
            b = p["binding"]
            if type(b) is not dict or set(b) != {"url", "packet_sha256", "witness_sha256", "witness_at"} or self._ever_armed:
                raise ValueError("Invalid original arm binding")
            url = httpx.URL(b["url"])
            if (
                url.scheme != "http"
                or url.host not in {"127.0.0.1", "localhost", "::1"}
                or url.path != "/v1/builder/managed-runs/cancel"
                or url.query
                or url.fragment
                or url.username
                or url.password
            ):
                raise ValueError("Invalid local cancel endpoint")
            for key in ["packet_sha256", "witness_sha256"]:
                if type(b[key]) is not str or len(b[key]) != 64 or any(c not in "0123456789abcdef" for c in b[key]):
                    raise ValueError("Invalid binding digest")
            if type(b["witness_at"]) not in {float, int} or not 0 <= time.time() - b["witness_at"] <= 5:
                raise ValueError("Stale owner process witness")
            self._binding = (str(url), b["packet_sha256"])
            self._ever_armed = True
            self._expires_at = min(p["issued_at"], b["witness_at"]) + 5
        elif p["binding"] is not None:
            raise ValueError("Unexpected owner binding")
        if p["action"] == "disarm":
            self.disarm()
        self._seen.add(p["nonce"])
        return {"phase": "armed" if self._binding else "disarmed", "events": list(self.events)}

    def disarm(self) -> None:
        """Fixture teardown only: clear fault state, never contact Runtime."""
        self._binding = None
        self._expires_at = None

    def consume(self, request: httpx.Request, packet: object) -> bool:
        if self._binding is not None and (self._expires_at is None or time.time() > self._expires_at):
            binding = self._binding
            self._binding = None
            self.events.append({"phase": "arm_witness_expired", "binding_sha256": digest(list(binding))})
            return False  # Expired witness never drops a real request.
        if request.method != "POST" or self._binding != (str(request.url), digest(packet)):
            return False
        self._binding = None  # Synchronous one-shot, no await/serialization lock.
        self.events.append(
            {"phase": "original_cancel_not_delivered", "delivered": False, "binding_sha256": digest([str(request.url), digest(packet)])}
        )
        return True


class PerRPCFaultTransport(httpx.AsyncBaseTransport):
    def __init__(self, gate: FaultGate, transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None):
        self.gate = gate
        self.factory = transport_factory or (lambda: httpx.AsyncHTTPTransport(retries=0))

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # httpx json packets are in-memory. Never persist header/body or inspect
        # authorization. Only original exact cancel packet can consume the gate.
        if self.gate._binding and request.method == "POST" and str(request.url) == self.gate._binding[0]:
            raw = await request.aread()
            if len(raw) > LIMIT:
                raise ValueError("Fixture request too large")
            try:
                packet = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                packet = None
            if self.gate.consume(request, packet):
                raise httpx.ConnectError("Fixture original cancel nondelivery", request=request)
        async with self.factory() as inner:
            response = await inner.handle_async_request(request)
            try:
                data = bytearray()
                async for part in response.aiter_raw():
                    if len(data) + len(part) > LIMIT:
                        raise ValueError("Managed Runtime response too large")
                    data.extend(part)
                return httpx.Response(
                    response.status_code, headers=response.headers, content=bytes(data), request=request, extensions=response.extensions
                )
            finally:
                await response.aclose()

    async def aclose(self) -> None:
        # AsyncClient closes this reusable outer wrapper after EVERY RPC.
        # Gate and subsequent fresh inner transports must remain available.
        pass
