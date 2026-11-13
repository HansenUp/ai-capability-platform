"""Cryptographic fixture/package and actual Gateway dependency resolver checks."""
import asyncio
import importlib.util
import json
from pathlib import Path

import httpx


def fixture_module():
    path = Path(__file__).resolve().parents[3] / "scripts" / "builder_skills_browser_fixture.py"
    spec = importlib.util.spec_from_file_location("builder_skills_fixture_test_source", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_signed_repository_package_and_no_false_governance_claim(tmp_path, monkeypatch):
    from capability_gateway import skill_sign, state
    monkeypatch.setattr(state, "skills", state.skills)
    monkeypatch.setattr(state, "skill_store", state.skill_store)
    result = fixture_module().install(tmp_path)
    record = asyncio.run(state.skills.get("ticket-summary", "1.0.0"))
    package = asyncio.run(state.skill_store.get(record.package_key))
    files = skill_sign.read_tgz(package)
    body = files.pop(skill_sign.MANIFEST)
    signature = json.loads(files.pop(skill_sign.SIGNATURE))
    trust = json.loads(Path(result["trust_file"]).read_text())
    assert skill_sign.verify(body, signature, trust)
    assert skill_sign.sha256_hex(body) == result["manifest_sha256"]
    assert skill_sign.sha256_hex(package) == result["package_sha256"]
    assert json.loads(body)["files"] == skill_sign.file_entries(files)
    original = Path(__file__).resolve().parents[3] / "skills" / "ticket-summary"
    assert files["SKILL.md"] == (original / "SKILL.md").read_bytes()
    assert record.status == "listed" and record.manifest["fixture_initialization"] is True
    assert record.manifest["scan"] is None and record.manifest["eval"] is None
    assert not result["business_approval"] and not result["evaluation_executed"]
    assert not result["runtime_loaded_or_executed"]
    assert not skill_sign.verify(body + b" ", signature, trust)
    assert not list(tmp_path.rglob("*.pem"))


def test_actual_gateway_resolver_requires_both_existing_grants(tmp_path, monkeypatch):
    from capability_gateway import config, state
    from capability_gateway.catalog import MemoryCatalog
    from capability_gateway.main import app
    monkeypatch.setattr(state, "skills", state.skills)
    monkeypatch.setattr(state, "skill_store", state.skill_store)
    monkeypatch.setattr(state, "catalog", MemoryCatalog())
    monkeypatch.setattr(config, "KEYCLOAK_TOKEN_URL", None)
    fixture_module().install(tmp_path)
    async def execute():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as c:
            body = {"agent_id":"real-target","tenant":"default",
                    "skills":[{"name":"ticket-summary","version":"1.0.0"}],
                    "tools":["ticket.search","ticket.get"],"discovery_scope":[]}
            good = await c.post("/skills/resolve",json=body)
            assert good.status_code == 200, good.text
            rec = await state.skills.get("ticket-summary","1.0.0")
            assert good.json()["lock"] == [{"name":rec.name,"version":rec.version,
                                            "manifest_sha256":rec.manifest_sha256}]
            assert good.json()["risk_level"] == "read"
            missing = await c.post("/skills/resolve",json=body | {"tools":["ticket.search"]})
            assert missing.status_code == 409 and missing.json()["code"] == "capability_not_granted"
            foreign = await c.post("/skills/resolve",json=body | {"tenant":"foreign"})
            assert foreign.status_code == 409 and foreign.json()["code"] == "skill_tenant_mismatch"
            revoked = rec.model_copy(update={"status":"revoked"})
            await state.skills.save(revoked, [])
            denied = await c.post("/skills/resolve",json=body)
            assert denied.status_code == 409 and denied.json()["code"] == "skill_not_listed"
    asyncio.run(execute())
