"""Current authority for governed quality children, never a same-name fallback."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select

from runtime.api.auth import Principal, approver_denial
from runtime.execution import governed_profile
from runtime.quality import common, datasets, regression, source_contracts
from runtime.run.invariant import message_hash
from runtime.state import db


async def is_governed_child(run_id: str) -> bool:
    """Discriminate from the frozen source, even if current config was changed."""
    async with db.SessionLocal() as session:
        child = await session.scalar(select(regression.QualityRegressionChild).where(
            regression.QualityRegressionChild.run_id == run_id))
        if child is None:
            return False
        parent = await session.get(regression.QualityRegression, child.regression_id)
        dataset = await session.get(datasets.QualityDataset, parent.dataset_id) if parent else None
        if dataset is None or not isinstance(dataset.frozen_cases, list):
            raise HTTPException(409, "quality source discriminator unavailable")
        return any(isinstance(case, dict) and ("interactive_evidence" in case or "write_evidence" in case)
                   for case in dataset.frozen_cases)


async def resolve(run: db.Run, principal: Principal, *, approval: bool = False) -> db.AgentVersion | None:
    async with db.SessionLocal() as session:
        created = await session.get(db.RunEventRow, (run.run_id, 1))
        if created is not None and not isinstance(created.payload, dict):
            raise HTTPException(409, "quality creation evidence unavailable")
        marker = (created.payload or {}).get("rollout") if created else None
        child = await session.scalar(select(regression.QualityRegressionChild).where(
            regression.QualityRegressionChild.run_id == run.run_id))
        if child is None:
            if isinstance(marker, str) and marker.startswith("quality:"):
                raise HTTPException(409, "quality child provenance unavailable")
            return None
        parent = await session.get(regression.QualityRegression, child.regression_id, populate_existing=True)
        if parent is None or not isinstance(parent.binding, dict):
            raise HTTPException(409, "quality parent unavailable")
        agent = await session.scalar(select(db.AgentVersion).where(
            db.AgentVersion.tenant_id == parent.tenant_id, db.AgentVersion.agent_id == parent.agent_id,
            db.AgentVersion.version == parent.agent_version))
        dataset = await session.get(datasets.QualityDataset, parent.dataset_id, populate_existing=True)
        if (dataset is None or not isinstance(dataset.frozen_cases, list)
                or any(not isinstance(case, dict) for case in dataset.frozen_cases)
                or dataset.dataset_digest != parent.binding.get("dataset_digest")
                or datasets.frozen_digest(dataset, dataset.frozen_cases) != dataset.dataset_digest):
            raise HTTPException(409, "quality frozen dataset binding unavailable")
        bound_governed = any("interactive_evidence" in case or "write_evidence" in case for case in dataset.frozen_cases)
        if agent is not None and not governed_profile.enabled(agent) and not bound_governed:
            return None  # Existing one-shot quality contracts keep their behavior.
        if (agent is None or not governed_profile.enabled(agent) or governed_profile.kind_of(agent) is None
                or run.tenant_id != principal.tenant_id or parent.tenant_id != principal.tenant_id
                or run.subject != parent.subject or run.agent_id != parent.agent_id or run.agent_version != parent.agent_version
                or run.session_id != parent.regression_id
                or common.config_digest(agent) != parent.binding.get("config_digest")
                or common.snapshot_digest(agent) != parent.binding.get("snapshot_digest")
                or child.binding_digest != regression.case_binding(parent, child.case_id)
                or created is None or created.type != "run.created" or marker != "quality:" + child.binding_digest
                or run.model_alias != agent.model_alias
                or any(created.payload.get(key) != value for key, value in {
                    "subject": parent.subject, "agent_id": parent.agent_id,
                    "agent_version": parent.agent_version, "model_alias": agent.model_alias,
                }.items())
                or not isinstance(created.payload.get("quality_source"), dict)
                or any(created.payload["quality_source"].get(key) != value for key, value in {
                    "protocol": common.PROTOCOL, "config_digest": common.config_digest(agent),
                    "snapshot_digest": common.snapshot_digest(agent),
                }.items())
                or type(created.payload["quality_source"].get("agent_revision")) is not int
                or created.payload["quality_source"]["agent_revision"] < 1):
            raise HTTPException(409, "governed quality Run snapshot binding differs")
        from runtime.api.rollout import in_allowlist

        if agent.status != "published" or (agent.rollout_percent == 0 and not in_allowlist(agent, parent.subject)):
            raise HTTPException(404, "governed quality candidate execution grant unavailable")
        if principal.subject != parent.subject and (not approval or approver_denial(principal, parent.subject) is not None
                                                    or governed_profile.kind_of(agent) != "write"):
            raise HTTPException(404, "governed quality Run unavailable")
        from runtime.api import agent_access
        from runtime.quality.report import _owner_access
        from runtime.rag.execution import current_principal
        from runtime.rag.retrieval import RagError

        try:
            current = await current_principal(agent, principal.token, principal.subject)
        except RagError as exc:
            raise HTTPException(401, "governed quality signed identity unavailable") from exc
        if not await agent_access.allowed(agent.agent_id, current):
            raise HTTPException(404, "governed quality current permission unavailable")
        if not await _owner_access(session, parent, current if current.subject == parent.subject else None):
            raise HTTPException(404, "governed quality owner permission unavailable")
        dataset = await session.get(datasets.QualityDataset, parent.dataset_id, populate_existing=True)
        if (dataset is None or not isinstance(dataset.frozen_cases, list)
                or any(not isinstance(case, dict) for case in dataset.frozen_cases)
                or dataset.state != "frozen" or dataset.tenant_id != parent.tenant_id
                or dataset.subject != parent.subject or dataset.agent_id != parent.agent_id
                or dataset.dataset_digest != parent.binding.get("dataset_digest")
                or dataset.revision != parent.binding.get("dataset_revision")
                or datasets.frozen_digest(dataset, dataset.frozen_cases or []) != dataset.dataset_digest):
            raise HTTPException(409, "governed quality dataset changed")
        case = next((case for case in dataset.frozen_cases or [] if case.get("case_id") == child.case_id), None)
        stored = await session.get(db.RunInput, run.run_id, populate_existing=True)
        original = [{"role": "user", "content": case.get("input")}] if case is not None else []
        if (case is None or stored is None or stored.messages != original or stored.fingerprint != message_hash(original)
                or created.payload.get("initial_messages_hash") != message_hash(original)):
            raise HTTPException(409, "governed quality immutable input differs")
        await source_contracts.recheck_case(session, agent, current if current.subject == parent.subject else None, case,
                                          tenant_id=parent.tenant_id, subject=parent.subject)
        return agent
