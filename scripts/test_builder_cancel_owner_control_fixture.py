import asyncio
import time
import uuid

import builder_cancel_owner_control_fixture as module
import httpx
from builder_cancel_fault_fixture import FaultGate, create_owner_directory, signed_command
from fastapi import FastAPI


def fixture(tmp_path):
    p = tmp_path / "private"
    create_owner_directory(p)
    gate = FaultGate(p, fixture_opt_in=True)
    app = FastAPI()
    module.install(app, gate, fixture_opt_in=True)
    return p, gate, app


def command(p):
    nonce = uuid.uuid4().hex
    signed_command(p, {"action": "read", "nonce": nonce, "issued_at": time.time(), "binding": None}, p / (nonce + ".json"))
    return nonce + ".json"


def test_owner_authorization_and_replay(tmp_path):
    async def run():
        p, g, app = fixture(tmp_path)
        name = command(p)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1)), base_url="http://fixture") as c:
            assert (await c.post(module.OWNER_PATH, json={"command_file": name})).status_code == 403
            headers = {module.OWNER_HEADER: (p / "secret").read_bytes().hex()}
            assert (
                await c.post(module.OWNER_PATH, headers={**headers, "Origin": "http://fixture"}, json={"command_file": name})
            ).status_code == 403
            response = await c.post(module.OWNER_PATH, headers=headers, json={"command_file": name})
            assert response.status_code == 200 and response.json() == {"phase": "disarmed", "events": []}
            assert (await c.post(module.OWNER_PATH, headers=headers, json={"command_file": name})).status_code == 422

    asyncio.run(run())


def test_foreign_client_cannot_use_owner_secret(tmp_path):
    async def run():
        p, g, app = fixture(tmp_path)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("203.0.113.9", 1)), base_url="http://fixture") as c:
            assert (
                await c.post(
                    module.OWNER_PATH,
                    headers={module.OWNER_HEADER: (p / "secret").read_bytes().hex(), "X-Forwarded-For": "127.0.0.1"},
                    json={"command_file": command(p)},
                )
            ).status_code == 403

    asyncio.run(run())


def test_filename_tamper_and_hmac_are_rejected(tmp_path):
    async def run():
        p, g, app = fixture(tmp_path)
        name = command(p)
        content = (p / name).read_text().replace('"action":"read"', '"action":"disarm"')
        (p / name).write_text(content)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1)), base_url="http://fixture") as c:
            headers = {module.OWNER_HEADER: (p / "secret").read_bytes().hex()}
            assert (await c.post(module.OWNER_PATH, headers=headers, json={"command_file": "../secret"})).status_code == 422
            assert (await c.post(module.OWNER_PATH, headers=headers, json={"command_file": name})).status_code == 422

    asyncio.run(run())
