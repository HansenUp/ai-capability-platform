"""Declared local Skills must load; Gateway locks never depend on local files."""
import dataclasses
from uuid import uuid4

from sqlalchemy import select

from ai_contract import RiskLevel
from runtime.api import admin
from runtime.state import db


def create(client, skill):
    agent = 'local-skill-' + uuid4().hex[:10]
    response = client.post('/admin/agents', json={'agent_id': agent, 'version': '1',
                           'config': {'tools': [], 'skills': [skill]}})
    assert response.status_code == 201, response.text
    return agent


def test_missing_local_skill_blocks_publish_without_publishing_partial_configuration(client, monkeypatch):
    monkeypatch.setattr(admin, 'settings', dataclasses.replace(admin.settings, tool_dispatch='local'))
    agent = create(client, {'name': 'definitely-missing-builder-local-skill', 'version': '1'})
    response = client.post(f'/admin/agents/{agent}/versions/1/publish', json={'eval_passed': True})
    assert response.status_code == 409, response.text
    assert response.json()['code'] == 'SKILL_VERIFY_FAILED'

    async def read():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == agent))
            return row.status, row.skills_digest, row.skills_lock

    assert client.portal.call(read) == ('draft', None, None)


def test_gateway_signed_lock_publishes_without_reading_unrelated_local_skill_directory(client, monkeypatch):
    lock = [{'name': 'remote-only-signed-skill', 'version': '1', 'manifest_sha256': 'a' * 64}]

    async def resolve(*args):
        return admin.SkillResolution(lock, RiskLevel.READ)

    def forbidden(*args):
        raise AssertionError('A signed lock must not read the local development Skill directory')

    monkeypatch.setattr(admin, 'resolve_skills', resolve)
    monkeypatch.setattr(admin, 'load_skills', forbidden)
    agent = create(client, {'name': 'remote-only-signed-skill', 'version': '1'})
    response = client.post(f'/admin/agents/{agent}/versions/1/publish', json={'eval_passed': True})
    assert response.status_code == 200, response.text
    assert response.json()['skills_lock'] == lock

    async def read():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == agent))
            return row.status, row.skills_digest, row.skills_lock

    assert client.portal.call(read) == ('published', None, lock)
