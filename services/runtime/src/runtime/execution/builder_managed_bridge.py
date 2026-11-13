"""ToolBroker-only bridge to current-human Console Builder read/candidate tools."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from runtime.api import workbench
from runtime.config import settings
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_loop as contract
from runtime.execution import builder_managed_profiles as profiles
from runtime.rag.execution import current_principal
from runtime.run import invariant
from runtime.state import db

_transport = None


class ManagedBridgeError(ValueError):
    code = "BUILDER_MANAGED_BINDING_INVALID"


def invalid():
    raise ManagedBridgeError("Managed Builder delegation unavailable or changed")


def validate_source_bundle(bundle, plan_input, *, tenant, subject, session_id, turn_id):
    from ai_contract import builder_human_sources_v1 as sources
    from runtime.execution import builder_multiturn_sources_v1 as human
    if type(subject) is not str or not subject.startswith("human:") or not subject[6:]:
        invalid()
    try:
        sources.source_catalog(bundle)
        human.bind_plan_input(bundle, plan_input)
        scope = bundle["scope"]
        if (scope["tenant_id"] != tenant or scope["user_id"] != subject.removeprefix("human:")
                or scope["session_id"] != session_id or bundle["current_turn_id"] != turn_id):
            invalid()
    except (ValueError, TypeError, KeyError, StopIteration):
        invalid()


async def load_binding(run_id: str, *, subject: str | None = None, tenant: str | None = None, allow_submitted: bool = False) -> dict:
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        stored = await session.get(db.RunInput, run_id)
        created = await session.get(db.RunEventRow, (run_id, 1))
        if (
            run is None
            or stored is None
            or created is None
            or created.type != "run.created"
            or run.state not in ({"working", "submitted"} if allow_submitted else {"working"})
            or (subject is not None and run.subject != subject)
            or (tenant is not None and run.tenant_id != tenant)
        ):
            invalid()
        agent = await session.scalar(
            select(db.AgentVersion).where(
                db.AgentVersion.agent_id == run.agent_id,
                db.AgentVersion.version == run.agent_version,
                db.AgentVersion.tenant_id == run.tenant_id,
            )
        )
        if (
            agent is None
            or not definition.matches(agent)
            or run.model_alias != agent.model_alias
            or created.payload.get("model_alias") != agent.model_alias
        ):
            invalid()
        messages = stored.messages
        if (
            stored.fingerprint != invariant.message_hash(messages)
            or created.payload.get("initial_messages_hash") != stored.fingerprint
            or type(messages) is not list
            or len(messages) != 1
            or set(messages[0]) != {"role", "content"}
            or messages[0]["role"] != "user"
        ):
            invalid()
        try:
            binding = json.loads(messages[0]["content"])
        except (ValueError, TypeError):
            invalid()
        if (
            type(binding) is not dict
            or set(binding) != ({"protocol", "session_id", "turn_id", "definition_digest", "plan_input", "operator_role"}
                | ({"source_bundle"} if run.agent_version in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"} else set()))
            or binding["protocol"] != "managed-builder-input-v1"
            or type(binding["session_id"]) is not str
            or re.fullmatch(r"[a-f0-9]{32,64}", binding["session_id"]) is None
            or type(binding["turn_id"]) is not str
            or re.fullmatch(r"[a-f0-9]{32}", binding["turn_id"]) is None
            or binding["operator_role"] not in {"ADMIN", "TENANT_ADMIN", "PLATFORM_ADMIN"}
            or binding["definition_digest"] != definition.definition_digest(run.tenant_id, run.agent_version)
            or run.session_id != definition.runtime_session_id(binding["session_id"])
            or created.payload.get("rollout") != "managed-builder:" + binding["turn_id"]
            or created.payload.get("subject") != run.subject
            or created.payload.get("agent_id") != run.agent_id
            or created.payload.get("agent_version") != run.agent_version
        ):
            invalid()
        from runtime.execution.builder_planner import PlanInput

        body = PlanInput.model_validate(binding["plan_input"])
        if body.model_dump(mode="json") != binding["plan_input"]:
            invalid()
        if run.agent_version in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
            validate_source_bundle(binding["source_bundle"], body, tenant=run.tenant_id,
                                   subject=run.subject, session_id=binding["session_id"], turn_id=binding["turn_id"])
        return {**binding, "tenant_id": run.tenant_id, "subject": run.subject, "run_id": run_id, "agent_version": run.agent_version}


async def authorize_binding(binding: dict, credential: str):
    profiles.for_execution(binding["agent_version"])
    agent = db.AgentVersion(**definition.canonical_fields(binding["tenant_id"], binding["agent_version"]))
    async with asyncio.timeout(5):
        principal = await current_principal(agent, credential, binding["subject"])
        workbench.user_scope(principal)
    body = {"run_id": binding["run_id"], "definition_digest": binding["definition_digest"]}
    packet = {
        "protocol": "managed-builder-authorization-v1",
        "session_id": binding["session_id"],
        "turn_id": binding["turn_id"],
        "operator_role": binding["operator_role"],
        "body": body,
    }
    proof = sign_packet(packet, tenant=binding["tenant_id"], subject=binding["subject"], session_id=binding["session_id"])
    async with asyncio.timeout(20):
        async with httpx.AsyncClient(timeout=15, transport=_transport, follow_redirects=False) as client:
            reply = await client.post(
                callback_base() + "/builder/sessions/" + binding["session_id"] + "/managed-authorization/" + binding["turn_id"],
                json=body,
                headers={
                    "X-Console-Tenant": binding["tenant_id"],
                    "X-Console-User": binding["subject"].removeprefix("human:"),
                    "X-Console-Role": binding["operator_role"],
                    "X-AI-User-Token": credential,
                    HEADER: proof,
                },
            )
    if reply.status_code != 200 or len(reply.content) > 2048:
        invalid()
    result = reply.json()
    fields = {"protocol", "run_id", "session_id", "turn_id", "tenant_id", "subject", "definition_digest", "authorized", "source_digest"}
    if (
        type(result) is not dict
        or set(result) != fields
        or result["protocol"] != "managed-builder-authorization-result-v1"
        or any(result[key] != binding[key] for key in ("run_id", "session_id", "turn_id", "tenant_id", "subject", "definition_digest"))
        or result["authorized"] is not True
        or type(result["source_digest"]) is not str
        or re.fullmatch(r"[a-f0-9]{64}", result["source_digest"]) is None
    ):
        invalid()
    return principal


def callback_base() -> str:
    base = os.getenv("BUILDER_CONSOLE_CALLBACK_BASE_URL", "")
    url = urlsplit(base)
    if (
        url.scheme != "http"
        or url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        invalid()
    return base.rstrip("/")


def _payload(output, ref, run_id):
    if ref is not None:
        if type(ref) is not str or re.fullmatch(r"artifact://[a-f0-9]{32}", ref) is None:
            invalid()
        root = (Path(settings.workspace_dir) / run_id).resolve()
        path = (root / (ref.removeprefix("artifact://") + ".txt")).resolve()
        if not path.is_relative_to(root) or path.stat().st_size > contract.MAX_OBSERVATION_BYTES:
            invalid()
        output = json.loads(path.read_text(encoding="utf8"))
    if type(output) is not dict:
        invalid()
    return contract.bounded_observation(output)


async def observations(binding: dict) -> list[dict]:
    async with db.SessionLocal() as session:
        rows = (
            await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == binding["run_id"]).order_by(db.RunEventRow.seq))
        ).all()
        requested, result = {}, []
        for row in rows:
            if row.type == "tool.requested":
                requested[row.payload.get("call_id")] = row.payload.get("tool")
            elif row.type == "tool.result":
                if row.payload.get("status") != "ok":
                    invalid()
                value = _payload(row.payload.get("output"), row.payload.get("output_ref"), binding["run_id"])
                name = requested.get(row.payload.get("call_id"))
                validate_response(value, binding, name)
                result.append({"tool_name": name, "result": value["result"]})
        if len(result) > contract.MAX_STEPS:
            invalid()
        return result


def paired_context(rows, binding: dict, validator) -> dict:
    """New-protocol source context, preserving actual arguments and causal event IDs.

    Legacy observations remain unchanged. No argument is inferred from an output.
    Called only between completed tools, so pending requests are an invalid snapshot.
    """
    requested, consumed, result, trajectory = {}, set(), [], []
    previous_seq = 0
    for row in rows:
        if type(row.seq) is not int or row.seq <= previous_seq:
            invalid()
        previous_seq = row.seq
        if row.type not in {"tool.requested", "tool.result"}:
            continue
        payload = row.payload
        if type(payload) is not dict:
            invalid()
        call_id = payload.get("call_id")
        if type(call_id) is not str or re.fullmatch(r"[a-f0-9]{32}", call_id) is None:
            invalid()
        if row.type == "tool.requested":
            if call_id in requested or len(requested) != len(consumed) or len(requested) >= contract.MAX_STEPS:
                invalid()
            try:
                call = validator({"name": payload.get("tool"), "arguments": payload.get("input")})
                call = contract.bounded_observation(call)
            except (ValueError, TypeError):
                invalid()
            requested[call_id] = (row.seq, call)
            continue
        if call_id not in requested or call_id in consumed or payload.get("status") != "ok":
            invalid()
        seq, call = requested[call_id]
        value = _payload(payload.get("output"), payload.get("output_ref"), binding["run_id"])
        validate_response(value, binding, call["name"])
        consumed.add(call_id)
        result.append({"tool_name": call["name"], "result": value["result"]})
        trajectory.append(
            {
                "call_id": call_id,
                "tool_name": call["name"],
                "arguments": call["arguments"],
                "result": value["result"],
                "request_seq": seq,
                "result_seq": row.seq,
            }
        )
    if len(consumed) != len(requested):
        invalid()
    return {"observations": result, "trajectory": trajectory}


async def observation_context(binding: dict, *, validator) -> dict:
    """Read one owned Run event snapshot for the explicit native-tool protocol."""
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, binding["run_id"], populate_existing=True)
        if (
            run is None
            or run.tenant_id != binding["tenant_id"]
            or run.subject != binding["subject"]
            or run.agent_version != binding["agent_version"]
            or run.state != "working"
        ):
            invalid()
        rows = (
            await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == binding["run_id"]).order_by(db.RunEventRow.seq))
        ).all()
        return paired_context(rows, binding, validator)


def validate_response(value: dict, binding: dict, name: str):
    fields = {
        "protocol",
        "run_id",
        "session_id",
        "turn_id",
        "tenant_id",
        "subject",
        "definition_digest",
        "tool_name",
        "result",
        "result_digest",
    }
    if (
        set(value) != fields
        or value["protocol"] != "managed-builder-tool-observation-v1"
        or any(value[key] != binding[key] for key in ("run_id", "session_id", "turn_id", "tenant_id", "subject", "definition_digest"))
        or value["tool_name"] != name
        or hashlib.sha256(definition.canonical(value["result"])).hexdigest() != value["result_digest"]
    ):
        invalid()


async def staged_record_arguments(binding: dict) -> dict:
    """Read original recorded request, not an argument inferred from its result."""
    async with db.SessionLocal() as session:
        rows = (
            await session.scalars(
                select(db.RunEventRow)
                .where(db.RunEventRow.run_id == binding["run_id"], db.RunEventRow.type == "tool.requested")
                .order_by(db.RunEventRow.seq)
            )
        ).all()
    values = [row.payload.get("input") for row in rows if row.payload.get("tool") == "record_requirements"]
    if len(values) != 1 or type(values[0]) is not dict:
        invalid()
    return values[0]


async def execute(rc, tool, tool_input: dict, call_id: str):
    """Called by the original ToolBroker after its normal gate/audit path."""
    if rc is None or not definition.matches(rc.agent) or not call_id:
        invalid()
    binding = await load_binding(rc.run_id, subject=rc.gate.subject, tenant=rc.agent.tenant_id)
    selected = profiles.for_execution(binding["agent_version"])
    validator = (
        selected.decision.check_call
        if binding["agent_version"]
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
        else contract.check_call
    )
    call = validator({"name": tool.name, "arguments": tool_input})
    async with asyncio.timeout(5):
        principal = await current_principal(rc.agent, rc.credential, rc.gate.subject)
        workbench.user_scope(principal)
    body = {
        "run_id": rc.run_id,
        "call_id": call_id,
        "definition_digest": binding["definition_digest"],
        "tool_call": call,
        "candidate": None,
        "candidate_rejection": None,
        "compilation_evidence": None,
    }
    previous_v22 = None
    arguments_v22 = None
    if binding["agent_version"] in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
        from importlib import import_module
        adapter = import_module("runtime.execution.builder_managed_tools_v25" if binding["agent_version"] == "managed-builder-v25" else "runtime.execution.builder_managed_tools_v24" if binding["agent_version"] == "managed-builder-v24" else "runtime.execution.builder_managed_tools_v22")
        previous_v22 = await observations(binding)
        if any(item["tool_name"] == "record_requirements" for item in previous_v22):
            arguments_v22 = await staged_record_arguments(binding)
        body = adapter.build_callback_body(binding, call, previous_v22, arguments_v22, call_id=call_id)
    elif binding["agent_version"] in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"} and call["name"] == "record_requirements":
        staged = selected.decision.staged

        previous = await observations(binding)
        if [item["tool_name"] for item in previous] != ["read_current_draft"]:
            invalid()
        staged.compiler.observed_body(binding["plan_input"], staged.resource_observations(previous))
        record = staged.record_requirements(call["arguments"]["requirements"], binding["plan_input"])
        body["compilation_evidence"] = {"protocol": "builder-staged-callback-v1", "record_result": record}
    elif binding["agent_version"] in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21"} and call["name"] == "propose_selection":
        staged = selected.decision.staged

        previous = await observations(binding)
        # Full actual named observations, including the original recorded requirement.
        requirements = [item["result"] for item in previous if item["tool_name"] == "record_requirements"]
        if len(requirements) != 1:
            invalid()
        context = await staged_record_arguments(binding)
        plan, evidence = staged.compile_proposal_tool(call["arguments"], binding["plan_input"], previous)
        if plan.decision != "propose" or plan.draft is None:
            invalid()
        body["candidate"] = plan.draft.model_dump(mode="json")
        body["compilation_evidence"] = {
            "protocol": "builder-staged-callback-v1",
            "record_arguments": context,
            "record_result": requirements[0],
            "stage_evidence": evidence,
        }
    elif call["name"] == "propose_intent":
        decision = selected.decision
        previous = await observations(binding)
        body["compilation_evidence"] = call["arguments"]["intent"]
        try:
            plan, _ = decision.compile_observed_intent(call["arguments"]["intent"], binding["plan_input"], previous)
        except decision.CandidateRejected:
            body["candidate_rejection"] = "BUILDER_INTENT_REJECTED"
        else:
            if plan.decision != "propose" or plan.draft is None:
                invalid()
            body["candidate"] = plan.draft.model_dump(mode="json")
    base = callback_base()
    # V22 candidate service rechecks two current resource observations (90s).
    # This is callback I/O, still bounded by the unchanged outer Run wall.
    candidate_v22 = binding["agent_version"] in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"} and call["name"] == "propose_selection"
    callback_wall, callback_read = (100, 95) if candidate_v22 else (40, 35)
    async with asyncio.timeout(callback_wall):
        packet = tool_payload(body, session_id=binding["session_id"], turn_id=binding["turn_id"], operator_role=binding["operator_role"])
        proof = sign_packet(packet, tenant=binding["tenant_id"], subject=binding["subject"], session_id=binding["session_id"])
        async with httpx.AsyncClient(timeout=callback_read, transport=_transport, follow_redirects=False) as client:
            reply = await client.post(
                base.rstrip("/") + "/builder/sessions/" + binding["session_id"] + "/managed-tools/" + binding["turn_id"],
                json=body,
                headers={
                    "X-Console-Tenant": binding["tenant_id"],
                    "X-Console-User": principal.subject.removeprefix("human:"),
                    "X-Console-Role": binding["operator_role"],
                    "X-AI-User-Token": rc.credential,
                    HEADER: proof,
                },
            )
    if reply.status_code != 200 or len(reply.content) > contract.MAX_OBSERVATION_BYTES:
        raise ManagedBridgeError("Managed Builder tool unavailable; read the original run")
    value = reply.json()
    validate_response(value, binding, call["name"])
    await load_binding(rc.run_id, subject=rc.gate.subject, tenant=rc.agent.tenant_id)
    async with asyncio.timeout(5):
        await current_principal(rc.agent, rc.credential, rc.gate.subject)
    if binding["agent_version"] in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
        value = adapter.normalize_tool_result(binding, call, previous_v22, arguments_v22, value)
    return contract.bounded_observation(value)
