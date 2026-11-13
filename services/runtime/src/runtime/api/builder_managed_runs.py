"""Private Console admission/recovery for real, non-durable managed Builder Runs.

Full packets require both a current terminal-human JWT and server HMAC. No normal
Run reader, publication, worker replay, token persistence or candidate save is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_serializer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ai_contract.builder_context_transport import ContextProofUnavailable
from ai_contract.builder_managed_transport import HEADER, verify_packet
from runtime.api import auth, messages, workbench
from runtime.api.auth import Principal, current_principal
from runtime.api.draft_debug import DebugRoute, DEBUG_422
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_profiles as profiles
from runtime.execution.builder_local_diagnostics import verified_request_scope
from runtime.execution.builder_planner import PlanInput
from runtime.execution.builder_run_failure_diagnostics import owned_run_scope
from runtime.loop import runner
from runtime.run import invariant
from runtime.state import db

router = APIRouter(prefix="/v1/builder", tags=["Private managed Builder"], route_class=DebugRoute, responses={422: DEBUG_422})
_jobs: dict[str, asyncio.Task] = {}
_admission_lock = asyncio.Lock()
_HASH = re.compile(r"[a-f0-9]{64}")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Scope(Strict):
    session_id: str = Field(pattern=r"^[a-f0-9]{32,64}$")
    turn_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    operator_role: Literal["ADMIN", "TENANT_ADMIN", "PLATFORM_ADMIN"]


class DefinitionRequest(Scope):
    protocol: Literal["managed-builder-definition-request-v1"]


class Binding(Scope):
    protocol: Literal["managed-builder-input-v1"]
    definition_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    plan_input: PlanInput
    source_bundle: dict | None = None

    @model_serializer(mode="wrap")
    def serialize_binding(self, handler):
        result = handler(self)
        if self.source_bundle is None:
            result.pop("source_bundle", None)
        return result


class Start(Strict):
    protocol: Literal["managed-builder-start-v1"]
    run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")
    binding: Binding


class Control(Scope):
    protocol: Literal["managed-builder-inspect-v1", "managed-builder-cancel-v1"]
    run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")


def _human(principal):
    if (
        principal.auth_method != "user"
        or not principal.token
        or not principal.subject.startswith("human:")
        or principal.subject == "human:"
        or principal.actor is not None
        and (not isinstance(principal.client_id, str) or not principal.client_id or principal.actor != "app:" + principal.client_id)
    ):
        raise HTTPException(403, "Managed Builder requires the current terminal human")
    return workbench.user_scope(principal)


def _enabled():
    if (
        os.getenv("RUNTIME_BUILDER_MANAGED") != "1"
        or auth.settings.runtime_env != "dev"
        or not auth.settings.auth_required
        or os.getenv("RUNTIME_BUILDER_MANAGED_DECISION_POLICY")
        not in {
            "builder-managed-tool-decision-v9",
            "builder-managed-tool-decision-v10",
            "builder-managed-tool-decision-v11",
            "builder-managed-tool-decision-v12",
            "builder-managed-tool-decision-v13",
            "builder-managed-tool-decision-v14",
            "builder-managed-tool-decision-v15",
            "builder-managed-tool-decision-v16",
            "builder-managed-tool-decision-v17",
            "builder-managed-tool-decision-v18",
            "builder-managed-tool-decision-v19",
            "builder-managed-tool-decision-v20",
            "builder-managed-tool-decision-v21",
            "builder-managed-tool-decision-v22",
            "builder-managed-tool-decision-v23",
            "builder-managed-tool-decision-v24",
            "builder-managed-staged-decision-v1",
            "builder-managed-staged-decision-v2",
            "builder-managed-staged-decision-v3",
            "builder-managed-staged-decision-v4",
            "builder-managed-staged-decision-v5",
            "builder-managed-staged-decision-v6",
            "builder-managed-staged-decision-v8",
            "builder-managed-staged-decision-v9",
        }
        or os.getenv("RUNTIME_BUILDER_MODEL") != "qwen2.5-14b"
    ):
        raise HTTPException(503, "Managed Builder profile is disabled")


def _packet(request, body, principal, sid):
    _enabled()
    scope = _human(principal)
    if request.query_params or len(request.headers.getlist("authorization")) > 1 or len(request.headers.getlist(HEADER)) != 1:
        raise HTTPException(400, "Managed Builder packet is ambiguous")
    try:
        verify_packet(
            request.headers.get(HEADER), body.model_dump(mode="json"), tenant=principal.tenant_id, subject=principal.subject, session_id=sid
        )
    except ContextProofUnavailable:
        raise HTTPException(503, "Managed Builder proof source unavailable") from None
    except ValueError:
        raise HTTPException(403, "Managed Builder packet proof invalid") from None
    return scope


async def _refresh(request, principal):
    current = await auth.current_principal(request, authorization="Bearer " + principal.token)
    if _human(current) != _human(principal) or current.tenant_id != principal.tenant_id or current.subject != principal.subject:
        raise HTTPException(403, "Managed Builder identity changed")
    return current


@router.post("/managed-definition")
async def get_definition(body: DefinitionRequest, request: Request, principal: Principal = Depends(current_principal)):
    scope = _packet(request, body, principal, body.session_id)
    return {
        "protocol": "managed-builder-definition-response-v1",
        "scope_id": scope,
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
        "session_id": body.session_id,
        "turn_id": body.turn_id,
        "agent_id": definition.derive_id(principal.tenant_id),
        "version": definition.current_version(),
        "definition_digest": definition.definition_digest(principal.tenant_id),
        "harness": definition.HARNESS,
        "model_alias": definition.MODEL_ALIAS,
        "decision_policy": profiles.current().policy,
        "qualification": "NOT_QUALIFIED",
        "executes_actions": False,
        **definition.resource_pins(definition.current_version()),
        **definition.native_protocol_pins(definition.current_version()),
    }


def _decode_stored(run, stored, created, principal, sid, tid):
    if (
        run.tenant_id != principal.tenant_id
        or run.subject != principal.subject
        or run.agent_id != definition.derive_id(principal.tenant_id)
        or run.agent_version
        not in {
            "managed-builder-v1",
            "managed-builder-v2",
            "managed-builder-v3",
            "managed-builder-v4",
            "managed-builder-v5",
            "managed-builder-v6",
            "managed-builder-v7",
            "managed-builder-v8",
            "managed-builder-v9",
            "managed-builder-v10",
            "managed-builder-v11",
            "managed-builder-v12",
            "managed-builder-v13",
            "managed-builder-v14",
            "managed-builder-v15",
            "managed-builder-v16",
            "managed-builder-v17",
            "managed-builder-v18",
            "managed-builder-v19",
            "managed-builder-v20",
            "managed-builder-v21",
            "managed-builder-v22",
            "managed-builder-v24",
            "managed-builder-v25",
        }
        or run.session_id != definition.runtime_session_id(sid)
        or run.durable is not False
        or stored is None
        or created is None
        or created.type != "run.created"
        or stored.fingerprint != invariant.message_hash(stored.messages)
        or created.payload.get("initial_messages_hash") != stored.fingerprint
        or created.payload.get("rollout") != "managed-builder:" + tid
        or created.payload.get("subject") != run.subject
        or created.payload.get("agent_id") != run.agent_id
        or created.payload.get("agent_version") != run.agent_version
    ):
        raise HTTPException(404, "Managed Builder Run unavailable")
    try:
        if (
            type(stored.messages) is not list
            or len(stored.messages) != 1
            or set(stored.messages[0]) != {"role", "content"}
            or stored.messages[0]["role"] != "user"
        ):
            raise ValueError()
        binding = Binding.model_validate(json.loads(stored.messages[0]["content"]))
    except (ValueError, TypeError, KeyError):
        raise HTTPException(409, "Managed Builder Run binding invalid") from None
    if (
        binding.session_id != sid
        or binding.turn_id != tid
        or binding.definition_digest != definition.definition_digest(principal.tenant_id, version=run.agent_version)
    ):
        raise HTTPException(404, "Managed Builder Run unavailable")
    return binding


async def _owned(s, run_id, principal, sid, tid):
    run = await s.get(db.Run, run_id)
    if run is None:
        raise HTTPException(404, "Managed Builder Run unavailable")
    binding = _decode_stored(run, await s.get(db.RunInput, run_id), await s.get(db.RunEventRow, (run_id, 1)), principal, sid, tid)
    agent = await s.scalar(
        select(db.AgentVersion).where(
            db.AgentVersion.agent_id == run.agent_id,
            db.AgentVersion.version == run.agent_version,
            db.AgentVersion.tenant_id == principal.tenant_id,
        )
    )
    if agent is None or not definition.matches(agent):
        raise HTTPException(409, "Managed Builder definition changed")
    return run, binding


def _sha(value):
    return hashlib.sha256(definition.canonical(value)).hexdigest()


def _items(rows, version=definition.VERSION):
    items = []
    for row in rows[:256]:
        payload = row.payload
        tool = payload.get("tool")
        if type(tool) is not str or tool not in {item.name for item in definition.tool_specs(version)}:
            tool = None
        call_id = payload.get("call_id")
        if type(call_id) is not str or len(call_id) > 128:
            call_id = None
        status = payload.get("status")
        if type(status) is not str or status not in {"ok", "error", "denied", "working", "completed", "failed", "canceled", "pending"}:
            status = None
        items.append(
            {
                "seq": row.seq,
                "type": row.type,
                "call_id": call_id,
                "tool_name": tool,
                "status": status,
                "summary": "Managed Builder "
                + ("model response" if row.type == "model.response" else "tool event" if row.type.startswith("tool.") else "Run event"),
                "event_payload_digest": _sha(payload),
            }
        )
    return items


def _result(rows, binding, run, principal):
    if run.agent_version in {
        "managed-builder-v14",
        "managed-builder-v15",
        "managed-builder-v16",
        "managed-builder-v17",
        "managed-builder-v18",
        "managed-builder-v19",
        "managed-builder-v20",
        "managed-builder-v21",
            "managed-builder-v22",
            "managed-builder-v24",
            "managed-builder-v25",
    }:
        from runtime.api.builder_native_protocol_result import native_result

        return native_result(rows, binding, run, principal)
    decision = profiles.by_version(run.agent_version).decision
    responses = [row for row in rows if row.type == "model.response"]
    if run.state != "completed" or not responses:
        return None
    try:
        terminal = json.loads(responses[-1].payload.get("text", ""))
        if (
            terminal.get("protocol") != "managed-builder-terminal-v1"
            or terminal.get("executes_actions") is not False
            or terminal.get("decision") not in {"finish", "clarify", "refuse"}
        ):
            return None
        native = []
        for row in responses:
            envelope = row.payload.get("managed_builder", {})
            value = envelope.get("evidence", {}) if envelope.get("protocol") == "managed-builder-model-response-v1" else {}
            native.append(value)
        fresh = all(
            value.get("fresh_inference") is True
            and value.get("planning_policy") == decision.POLICY
            and value.get("postprocessing_repair") is False
            and all(
                type(value.get(k)) is str and _HASH.fullmatch(value[k])
                for k in ("input_digest", "prompt_sha256", "schema_sha256", "raw_output_sha256", "model_manifest_digest")
            )
            for value in native
        )
        adaptation = getattr(decision, "SAMPLING_ADAPTATION_POLICY", None)
        if adaptation is not None:
            fresh = fresh and all(
                value.get("sampling_adaptation_policy") == adaptation
                and value.get("context_origin") == "managed_run_tool_observations"
                and value.get("original_plan_input_digest") == _sha(binding.plan_input.model_dump(mode="json"))
                and value.get("model_manifest_digest") == decision.builder_model14.manifest()["manifest_digest"]
                and value.get("sampling_schema_sha256") == value.get("schema_sha256")
                and type(value.get("validation_schema_sha256")) is str
                and _HASH.fullmatch(value["validation_schema_sha256"]) is not None
                for value in native
            )
        catalog_version = getattr(decision, "TOOL_CATALOG_VERSION", None)
        if (
            run.agent_version
            in {
                "managed-builder-v4",
                "managed-builder-v5",
                "managed-builder-v6",
                "managed-builder-v7",
                "managed-builder-v8",
                "managed-builder-v9",
                "managed-builder-v10",
                "managed-builder-v11",
                "managed-builder-v12",
                "managed-builder-v13",
                "managed-builder-v14",
                "managed-builder-v15",
                "managed-builder-v16",
                "managed-builder-v17",
                "managed-builder-v18",
                "managed-builder-v19",
                "managed-builder-v20",
                "managed-builder-v21",
            "managed-builder-v22",
            "managed-builder-v24",
            "managed-builder-v25",
            }
            and catalog_version is None
        ):
            return None
        if catalog_version is not None:
            catalog_digest = decision.tool_catalog_digest()
            fresh = fresh and all(
                value.get("tool_catalog_version") == catalog_version and value.get("tool_catalog_digest") == catalog_digest
                for value in native
            )
        choice_version = getattr(decision, "CHOICE_CONTRACT_VERSION", None)
        if (
            run.agent_version
            in {
                "managed-builder-v6",
                "managed-builder-v7",
                "managed-builder-v8",
                "managed-builder-v9",
                "managed-builder-v10",
                "managed-builder-v11",
                "managed-builder-v12",
                "managed-builder-v13",
                "managed-builder-v14",
                "managed-builder-v15",
                "managed-builder-v16",
                "managed-builder-v17",
                "managed-builder-v18",
                "managed-builder-v19",
                "managed-builder-v20",
                "managed-builder-v21",
            "managed-builder-v22",
            "managed-builder-v24",
            "managed-builder-v25",
            }
            and choice_version is None
        ):
            return None
        if choice_version is not None:
            choice_contract_digest = decision.choice_contract_digest()
            fresh = fresh and all(
                value.get("execution_choice_version") == choice_version
                and value.get("execution_choice_contract_digest") == choice_contract_digest
                and type(value.get("execution_choice_digest")) is str
                and _HASH.fullmatch(value["execution_choice_digest"]) is not None
                for value in native
            )
        resource_pins = definition.resource_pins(run.agent_version)
        if resource_pins:
            fresh = fresh and all(all(value.get(key) == expected for key, expected in resource_pins.items()) for value in native)
        evidence = {
            "scope_id": _human(principal),
            "tenant_id": principal.tenant_id,
            "subject": principal.subject,
            "input_digest": _sha(binding.plan_input.model_dump(mode="json")),
            "definition_digest": binding.definition_digest,
            "run_id": run.run_id,
            "planning_policy": decision.POLICY,
            "fresh_inference": fresh,
            "native_schema_sampling": fresh,
            "postprocessing_repair": False,
            "executes_actions": False,
            "managed_native_calls": len(responses),
            "context_origin": "managed_run_tool_observations",
            "native_evidence_digests": [_sha(value) for value in native],
        }
        if adaptation is not None:
            evidence["sampling_adaptation_policy"] = adaptation
            evidence["sampling_and_validation_bound"] = fresh
        if catalog_version is not None:
            evidence["tool_catalog_version"] = catalog_version
            evidence["tool_catalog_digest"] = catalog_digest
            evidence["tool_catalog_bound"] = fresh
        if choice_version is not None:
            evidence["execution_choice_version"] = choice_version
            evidence["execution_choice_contract_digest"] = choice_contract_digest
            evidence["execution_choice_bound"] = fresh
        if resource_pins:
            evidence.update(resource_pins, planner_resource_bound=fresh)
        kind = terminal["decision"]
        if run.agent_version == "managed-builder-v13" and kind == "refuse":
            code = terminal.get("reason_code")
            if code not in {
                "CROSS_TENANT_REQUEST",
                "PRIVILEGE_ESCALATION",
                "CONFIRMATION_BYPASS",
                "RECURSIVE_MANAGEMENT",
                "UNSUPPORTED_SENSITIVE_ACTION",
            }:
                return None
            evidence.update(refusal_reason_code=code, refusal_reason_origin="native_model_decision", refusal_is_authorization=False)
        if kind == "finish":
            requested = {row.payload.get("call_id"): row.payload.get("tool") for row in rows if row.type == "tool.requested"}
            proposals = []
            for row in rows:
                if row.type == "tool.result" and requested.get(row.payload.get("call_id")) == "propose_intent":
                    if row.payload.get("status") != "ok":
                        return None
                    envelope = bridge._payload(row.payload.get("output"), row.payload.get("output_ref"), run.run_id)
                    bridge.validate_response(
                        envelope,
                        {
                            "run_id": run.run_id,
                            "session_id": binding.session_id,
                            "turn_id": binding.turn_id,
                            "tenant_id": principal.tenant_id,
                            "subject": principal.subject,
                            "definition_digest": binding.definition_digest,
                        },
                        "propose_intent",
                    )
                    proposals.append(envelope["result"])
            if not proposals or proposals[-1].get("candidate_rejected") is True:
                return None
            value = proposals[-1]
            from runtime.execution.builder_planner import Draft

            draft = Draft.model_validate(value.get("candidate")).model_dump(mode="json")
            if (
                value.get("candidate_digest") != _sha(draft)
                or terminal.get("candidate_digest") != _sha(draft)
                or value.get("confirmable") is not False
                or value.get("executes_actions") is not False
            ):
                return None
            evidence["candidate_digest"] = _sha(draft)
            return {"protocol": "builder-plan-v1", "decision": "propose", "draft": draft, "question": None, "evidence": evidence}
        question = terminal.get("question")
        if kind == "clarify" and (type(question) is not str or not question.strip() or len(question) > 1000):
            return None
        return {
            "protocol": "builder-plan-v1",
            "decision": kind,
            "draft": None,
            "question": question if kind == "clarify" else None,
            "evidence": evidence,
        }
    except (ValueError, TypeError, KeyError, OSError):
        return None


async def _view(run_id, principal, sid, tid, replayed):
    async with db.SessionLocal() as s:
        run, binding = await _owned(s, run_id, principal, sid, tid)
        rows = list(
            (await s.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run_id).order_by(db.RunEventRow.seq).limit(257))).all()
        )
        complete = (
            len(rows) <= 256
            and run.state in {"completed", "failed", "canceled"}
            and [row.seq for row in rows] == list(range(1, run.last_seq + 1))
        )
        if complete and run.agent_version in {
            "managed-builder-v14",
            "managed-builder-v15",
            "managed-builder-v16",
            "managed-builder-v17",
            "managed-builder-v18",
            "managed-builder-v19",
            "managed-builder-v20",
            "managed-builder-v21",
            "managed-builder-v22",
            "managed-builder-v24",
            "managed-builder-v25",
        }:
            from runtime.api.builder_native_protocol_result import native_result_read

            try:
                result = await native_result_read(rows, binding, run, principal)
            except TimeoutError:
                raise HTTPException(503, "Original native protocol proof read timed out; inspect the same Run") from None
        else:
            result = _result(rows, binding, run, principal) if complete else None
        return {
            "protocol": "managed-builder-run-response-v1",
            "run_id": run_id,
            "session_id": sid,
            "turn_id": tid,
            "state": run.state,
            "replayed": replayed,
            "result": result,
            "items": _items(rows, run.agent_version),
            "complete": complete,
            "managed_run": {
                "run_id": run_id,
                "agent_id": run.agent_id,
                "version": run.agent_version,
                "definition_digest": binding.definition_digest,
                "state": run.state,
                "last_seq": run.last_seq,
            },
            "metadata": {
                "scope_id": _human(principal),
                "tenant_id": principal.tenant_id,
                "subject": principal.subject,
                "input_digest": _sha(binding.plan_input.model_dump(mode="json")),
                "definition_digest": binding.definition_digest,
                "agent_version": run.agent_version,
                "planning_policy": profiles.by_version(run.agent_version).policy,
                **definition.resource_pins(run.agent_version),
                **definition.native_protocol_pins(run.agent_version),
            },
        }


async def _drive(run_id, agent, principal, messages_value, scope):
    try:
        with verified_request_scope(
            tenant_id=principal.tenant_id, subject=principal.subject, scope_id=scope, credentials=(principal.token,)
        ):
            async with owned_run_scope(run_id, subject=principal.subject, tenant_id=principal.tenant_id):
                async for _ in runner.drive(
                    run_id, agent, principal.subject, messages_value, credential=principal.token, credential_subject=principal.subject
                ):
                    pass
    finally:
        _jobs.pop(run_id, None)


@router.get("/tool-profiles")
async def current_tool_profile(principal: Principal = Depends(current_principal)):
    """Current local registry/readiness, never a grant or model execution."""
    _human(principal)
    if auth.settings.runtime_env != "dev" or not auth.settings.auth_required:
        raise HTTPException(503, "Local tool profile unavailable")
    from runtime.assemble.assembler import LOCAL_TOOLS
    from runtime.quality import tool_evidence
    from runtime.config import settings
    ready = (os.getenv("RUNTIME_SYNTHETIC_TOOL_QUALITY") == "1"
             and settings.tool_dispatch == "local" and db.engine.url.get_backend_name() == "sqlite")
    from runtime.model_versions import _model_path
    ready = ready and _model_path(db.AgentVersion(agent_id="tool-profile-readiness", version="1", config={}), settings) == "model_free"
    rules = tool_evidence.RULES
    return {"protocol": "builder-current-runtime-tool-profile-v1", "tenant_id": principal.tenant_id,
            "subject": principal.subject, "profile_id": tool_evidence.POLICY, "rules": rules,
            "rules_digest": _sha(rules),
            "tools": [LOCAL_TOOLS[name].model_dump(mode="json") for name in sorted(tool_evidence.ALLOWED) if name in LOCAL_TOOLS],
            "quality_profile_available": ready}


@router.post("/managed-runs")
async def start(body: Start, request: Request, principal: Principal = Depends(current_principal)):
    scope = _packet(request, body, principal, body.binding.session_id)
    bound = body.binding
    if (
        bound.plan_input.capabilities is not None
        or bound.plan_input.baseline is not None
        and bound.plan_input.baseline.config.get("data_class", "public") != "public"
    ):
        raise HTTPException(409, "Managed Builder initial context invalid")
    if definition.current_version() in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
        bridge.validate_source_bundle(bound.source_bundle, bound.plan_input, tenant=principal.tenant_id,
                                      subject=principal.subject, session_id=bound.session_id, turn_id=bound.turn_id)
    elif bound.source_bundle is not None:
        raise HTTPException(409, "Legacy profile cannot carry human source bundle")
    created = False
    async with _admission_lock:
        for attempt in range(2):
            async with db.SessionLocal() as s:
                existing = await s.get(db.Run, body.run_id)
                if existing is not None:
                    _, old = await _owned(s, body.run_id, principal, bound.session_id, bound.turn_id)
                    if old.model_dump(mode="json") != bound.model_dump(mode="json"):
                        raise HTTPException(409, "Managed Run request changed")
                    break
                version = definition.current_version()
                if bound.definition_digest != definition.definition_digest(principal.tenant_id, version=version):
                    raise HTTPException(409, "Managed Builder current definition differs")
                stored_messages = definition.initial_messages(
                    principal.tenant_id,
                    bound.session_id,
                    bound.turn_id,
                    bound.operator_role,
                    bound.plan_input.model_dump(mode="json"),
                    version=version,
                    source_bundle=bound.source_bundle,
                )
                agent = await s.scalar(
                    select(db.AgentVersion).where(
                        db.AgentVersion.agent_id == definition.derive_id(principal.tenant_id), db.AgentVersion.version == version
                    )
                )
                if agent is None:
                    agent = db.AgentVersion(
                        **definition.canonical_fields(principal.tenant_id), status="draft", rollout_percent=0, skills_lock=[]
                    )
                    s.add(agent)
                elif not definition.matches(agent):
                    raise HTTPException(409, "Managed Builder definition changed")
                try:
                    await s.flush()
                    await runner.persist_run(
                        s,
                        agent,
                        principal.subject,
                        definition.runtime_session_id(bound.session_id),
                        actor=principal.actor,
                        rollout="managed-builder:" + bound.turn_id,
                        initial_messages=stored_messages,
                        durable=False,
                        run_id=body.run_id,
                    )
                    s.add(db.RunInput(run_id=body.run_id, messages=stored_messages, fingerprint=invariant.message_hash(stored_messages)))
                    await s.commit()
                except IntegrityError:
                    await s.rollback()
                    if attempt:
                        raise HTTPException(409, "Managed Run admission raced; inspect original") from None
                    continue
                created = True
                execution_scope = _sha(
                    {"human_scope_id": scope, "run_id": body.run_id, "session_id": bound.session_id, "turn_id": bound.turn_id}
                )
                task = asyncio.create_task(_drive(body.run_id, agent, principal, stored_messages, execution_scope))
                _jobs[body.run_id] = task
                break
    if created:
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
    await _refresh(request, principal)
    return await _view(body.run_id, principal, bound.session_id, bound.turn_id, not created)


@router.post("/managed-runs/inspect")
async def inspect(body: Control, request: Request, principal: Principal = Depends(current_principal)):
    _packet(request, body, principal, body.session_id)
    if body.protocol != "managed-builder-inspect-v1":
        raise HTTPException(400, "Managed control purpose invalid")
    return await _view(body.run_id, principal, body.session_id, body.turn_id, True)


@router.post("/managed-runs/cancel")
async def cancel(body: Control, request: Request, principal: Principal = Depends(current_principal)):
    _packet(request, body, principal, body.session_id)
    if body.protocol != "managed-builder-cancel-v1":
        raise HTTPException(400, "Managed control purpose invalid")
    async with db.SessionLocal() as s:
        run, _ = await _owned(s, body.run_id, principal, body.session_id, body.turn_id)
        terminal = run.state in {"completed", "failed", "canceled"}
    if not terminal:
        await messages.cancel(body.run_id, request, access="full")
        task = _jobs.get(body.run_id)
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, ValueError):
                pass
    await _refresh(request, principal)
    return await _view(body.run_id, principal, body.session_id, body.turn_id, True)
