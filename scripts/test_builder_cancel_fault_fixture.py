import asyncio
import json
import time
import uuid

import httpx
import pytest
from builder_cancel_fault_fixture import FaultGate, PerRPCFaultTransport, create_owner_directory, digest, signed_command

URL = "http://127.0.0.1:5555/v1/builder/managed-runs/cancel"
PACKET = {
    "protocol": "managed-builder-cancel-v1",
    "run_id": "run_one",
    "session_id": "a" * 32,
    "turn_id": "b" * 32,
    "operator_role": "ADMIN",
}


def setup(tmp_path):
    private = tmp_path / "private"
    create_owner_directory(private)
    return private, FaultGate(private, fixture_opt_in=True)


def command(p, g, action="arm", **changes):
    payload = {
        "action": action,
        "nonce": uuid.uuid4().hex,
        "issued_at": time.time(),
        "binding": {"url": URL, "packet_sha256": digest(PACKET), "witness_sha256": "a" * 64, "witness_at": time.time()}
        if action == "arm"
        else None,
    }
    payload.update(changes)
    f = p / (payload["nonce"] + ".json")
    signed_command(p, payload, f)
    return f


def test_authorization_replay_permissions_and_freshness(tmp_path):
    p, g = setup(tmp_path)
    f = command(p, g)
    e = json.loads(f.read_bytes())
    e["hmac"] = "0" * 64
    f.write_text(json.dumps(e))
    with pytest.raises(ValueError):
        g.command(f)
    f = command(p, g, issued_at=time.time() - 10)
    with pytest.raises(ValueError):
        g.command(f)
    f = command(p, g)
    f.chmod(0o644)
    with pytest.raises(ValueError):
        g.command(f)
    f.chmod(0o600)
    g.command(f)
    with pytest.raises(ValueError):
        g.command(f)
    with pytest.raises(ValueError):
        g.command(command(p, g))
    assert g.command(command(p, g, "disarm"))["phase"] == "disarmed"
    assert g._binding is None and g._expires_at is None
    g.disarm()
    assert not g.consume(httpx.Request("POST", URL), PACKET)


def test_new_inner_every_rpc_and_shared_gate_survives_close(tmp_path):
    async def scenario():
        p, g = setup(tmp_path)
        g.command(command(p, g))
        sent = []
        pools = []

        def factory():
            async def forward(req):
                sent.append((str(req.url), req.headers.get("authorization")))
                return httpx.Response(200, stream=httpx.ByteStream(b'{"ok":true}'))

            pool = httpx.MockTransport(forward)
            pools.append(pool)
            return pool

        outer = PerRPCFaultTransport(g, factory)
        for method, url, packet in [("GET", URL, None), ("POST", URL, {**PACKET, "run_id": "other"})]:
            async with httpx.AsyncClient(transport=outer) as c:
                assert (await c.request(method, url, json=packet)).status_code == 200
        async with httpx.AsyncClient(transport=outer) as c:
            with pytest.raises(httpx.ConnectError):
                await c.post(URL, json=PACKET)
        async with httpx.AsyncClient(transport=outer) as c:
            assert (await c.post(URL, json=PACKET, headers={"Authorization": "Bearer private"})).json() == {"ok": True}
        assert len(pools) == 3 and len({id(p) for p in pools}) == 3 and len(g.events) == 1
        assert sent[-1][1] == "Bearer private" and "private" not in json.dumps(g.events)

    asyncio.run(scenario())


def test_slow_start_no_lock_and_response_bound(tmp_path):
    async def scenario():
        p, g = setup(tmp_path)
        g.command(command(p, g))
        entered = asyncio.Event()
        release = asyncio.Event()

        def factory():
            async def forward(req):
                entered.set()
                await release.wait()
                return httpx.Response(200, stream=httpx.ByteStream(b"x" * 262145))

            return httpx.MockTransport(forward)

        outer = PerRPCFaultTransport(g, factory)
        task = asyncio.create_task(outer.handle_async_request(httpx.Request("POST", "http://127.0.0.1:5555/start")))
        await entered.wait()
        with pytest.raises(httpx.ConnectError):
            await asyncio.wait_for(outer.handle_async_request(httpx.Request("POST", URL, json=PACKET)), 0.2)
        release.set()
        with pytest.raises(ValueError):
            await task

    asyncio.run(scenario())


def test_consume_expired_witness_forwards_original_request(tmp_path, monkeypatch):
    async def scenario():
        clock = [1000.0]
        monkeypatch.setattr("builder_cancel_fault_fixture.time.time", lambda: clock[0])
        p, g = setup(tmp_path)
        g.command(command(p, g))
        clock[0] = 1005.01
        sent = []

        def factory():
            async def forward(request):
                sent.append(True)
                return httpx.Response(200, stream=httpx.ByteStream(b"{}"))

            return httpx.MockTransport(forward)

        async with httpx.AsyncClient(transport=PerRPCFaultTransport(g, factory)) as c:
            assert (await c.post(URL, json=PACKET)).status_code == 200
        assert sent == [True] and g.events[0]["phase"] == "arm_witness_expired"
        assert all(e.get("delivered") is not False for e in g.events)

    asyncio.run(scenario())
