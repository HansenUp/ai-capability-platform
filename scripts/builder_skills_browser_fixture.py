"""Explicit disposable Skill seed, not a business upload/approval/evaluation.

The repository source is packaged and cryptographically signed. listed is fixture
initialization only; no real governance evaluation or Runtime loading is claimed.
Existing Gateway authorization and dependency resolution remain unchanged.
"""
import asyncio
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec


def install(temporary, *, tenant="default"):
    """Install one synthetic listed package in the existing disposable Gateway."""
    from capability_gateway import skill_sign, state
    from capability_gateway.skill_repo import MemorySkillRepo, SkillEvent, SkillVersion, now
    from capability_gateway.skill_store import FsStore

    root = Path(__file__).resolve().parents[1] / "skills" / "ticket-summary"
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    if "SKILL.md" not in files:
        raise RuntimeError("Skill fixture repository source unavailable")
    key = ec.generate_private_key(ec.SECP256R1())  # private key remains in memory only
    trust = skill_sign.jwks(key)
    source = skill_sign.build_tgz(files)
    manifest = {
        "schema": skill_sign.SCHEMA, "name": "ticket-summary", "version": "1.0.0", "tenant": tenant,
        "files": skill_sign.file_entries(files), "capabilities": ["cap.ticket.search", "cap.ticket.get"],
        "risk_level": "read", "data_class": "internal", "sandbox": "read-only",
        "scan": None, "eval": None, "submitted_by": "fixture-initializer",
        "reviewed_by": None, "signed_at": now().isoformat(),
        "fixture_initialization": True,
    }
    body = skill_sign.canonical(manifest)
    signature = skill_sign.sign(body, key)
    if not skill_sign.verify(body, signature, trust):
        raise RuntimeError("Skill fixture signature verification failed")
    package = skill_sign.build_tgz(files | {skill_sign.MANIFEST:body,
                                          skill_sign.SIGNATURE:skill_sign.canonical(signature)})
    location = Path(temporary) / "builder-skill-fixture"
    location.mkdir(parents=True, exist_ok=True, mode=0o700)
    trust_path = location / "trust-public.json"
    trust_path.write_text(json.dumps(trust))
    trust_path.chmod(0o600)
    store = FsStore(str(location / "packages"))
    repo = MemorySkillRepo()
    source_key = "skills/" + tenant + "/ticket-summary/1.0.0/source.tgz"
    package_key = "skills/" + tenant + "/ticket-summary/1.0.0/package.tgz"
    record = SkillVersion(
        name="ticket-summary",version="1.0.0",tenant=tenant,status="listed",manifest=manifest,
        manifest_sha256=skill_sign.sha256_hex(body),source_key=source_key,
        source_sha256=skill_sign.sha256_hex(source),package_key=package_key,
        package_sha256=skill_sign.sha256_hex(package),submitted_by="fixture-initializer",
        signature=signature,kid=signature["kid"],listed_at=now())
    async def initialize():
        await store.put(source_key, source)
        await store.put(package_key, package)
        await repo.create(record, SkillEvent(name=record.name,version=record.version,
                          event="fixture_initialized",actor="fixture-initializer",
                          detail={"business_approval":False,"evaluation_executed":False}))
    asyncio.run(initialize())
    state.skills, state.skill_store = repo, store
    return {"protocol":"builder-synthetic-skill-fixture-v1", "name":record.name,
            "version":record.version,"tenant":tenant,"manifest_sha256":record.manifest_sha256,
            "package_sha256":record.package_sha256,"trust_file":str(trust_path),
            "fixture_initialization":True,"business_approval":False,"evaluation_executed":False,
            "runtime_loaded_or_executed":False}
