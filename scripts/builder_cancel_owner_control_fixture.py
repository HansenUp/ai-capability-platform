"""Fixture-only owner installer. Parent explicitly opts in; no app is created here."""

from __future__ import annotations

import hmac
import ipaddress
import json
import re

from builder_cancel_fault_fixture import FaultGate, _secure
from fastapi import HTTPException, Request

OWNER_PATH = "/__fixture/managed-builder/cancel-fault-owner"
OWNER_HEADER = "X-Builder-Fixture-Owner"


def install(app, gate: FaultGate, *, fixture_opt_in: bool) -> None:
    if fixture_opt_in is not True:
        raise ValueError("Explicit fixture activation required")
    if any(getattr(route, "path", None) == OWNER_PATH for route in app.routes):
        raise ValueError("Owner control already installed")

    async def control(request: Request):
        # Never trust X-Forwarded-For, Origin or a browser business token.
        try:
            local = request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if not local or request.headers.get("origin") is not None:
            raise HTTPException(403, "Fixture owner authorization required")
        _secure(gate.directory, 0o700)
        _secure(gate.directory / "secret", 0o600)
        supplied = request.headers.get(OWNER_HEADER, "")
        expected = (gate.directory / "secret").read_bytes().hex()
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            raise HTTPException(403, "Fixture owner authorization required")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 512:
                raise HTTPException(422, "Invalid fixture command")
            raw.extend(chunk)
        try:
            body = json.loads(raw)
            if type(body) is not dict or set(body) != {"command_file"}:
                raise ValueError("shape")
            name = body["command_file"]
            if type(name) is not str or re.fullmatch(r"[a-f0-9]{32}\.json", name) is None:
                raise ValueError("filename")
            path = gate.directory / name
            _secure(path, 0o600)
            if path.stat().st_size > 8192:
                raise ValueError("size")
            # Bind immutable command filename to its signed nonce as well.
            packet = json.loads(path.read_bytes())
            if packet["payload"]["nonce"] + ".json" != name:
                raise ValueError("nonce")
            return gate.command(path)  # HMAC/freshness/replay/actions/permissions.
        except (ValueError, KeyError, TypeError, OSError):
            raise HTTPException(422, "Invalid or expired fixture command") from None

    app.add_api_route(OWNER_PATH, control, methods=["POST"], include_in_schema=False)
