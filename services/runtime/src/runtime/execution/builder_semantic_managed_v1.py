"""Protected v5 Runtime definition and immutable signed-source tool dispatch.

These are real runner/Broker tools. Only the Console's existing human action
can save. A confirmation phase is a distinct child Run, never parent revival.
"""

from __future__ import annotations

import hashlib
import json
import os
from copy import deepcopy
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from ai_contract import ToolSpec
from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v5 as semantic
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from runtime.execution import builder_managed_bridge as legacy_bridge
from runtime.llm.external_validation_v1 import ValidationConfig
from runtime.rag.execution import current_principal
from runtime.run import invariant
from runtime.state import db

HARNESS = "semantic-builder"
PLANNING = "semantic-builder-v5-planning"
CONFIRMATION = "semantic-builder-v5-confirmation"
V6_PLANNING = "semantic-builder-v6-planning"
V6_CONFIRMATION = "semantic-builder-v6-confirmation"
V7_PLANNING = "semantic-builder-v7-planning"
V7_CONFIRMATION = "semantic-builder-v7-confirmation"
V8_PLANNING = "semantic-builder-v8-planning"
V8_CONFIRMATION = "semantic-builder-v8-confirmation"
V9_PLANNING = "semantic-builder-v9-planning"
V9_CONFIRMATION = "semantic-builder-v9-confirmation"
VERSIONS = {
    PLANNING,
    CONFIRMATION,
    V6_PLANNING,
    V6_CONFIRMATION,
    V7_PLANNING,
    V7_CONFIRMATION,
    V8_PLANNING,
    V8_CONFIRMATION,
    V9_PLANNING,
    V9_CONFIRMATION,
}
INPUT = "builder-semantic-managed-input-v1"
_transport = None
RAW = {}  # Private in-flight original response, copied into its protected tool result.


def invalid():
    raise ValueError("Protected semantic Builder source unavailable or changed")


def semantic_of(binding):
    if type(binding) is not dict:
        invalid()
    protocol = binding.get("extract_protocol", semantic.PROTOCOL)
    if protocol == semantic.PROTOCOL:
        return semantic
    if protocol == "builder-semantic-extract-v6":
        from ai_contract import builder_semantic_extract_v6

        return builder_semantic_extract_v6
    if protocol == "builder-semantic-extract-v7":
        from ai_contract import builder_semantic_extract_v7

        return builder_semantic_extract_v7
    if protocol == "builder-semantic-extract-v8":
        from ai_contract import builder_semantic_extract_v8

        return builder_semantic_extract_v8
    if protocol == "builder-semantic-extract-v9":
        from ai_contract import builder_semantic_extract_v9

        return builder_semantic_extract_v9
    invalid()


def protocol_of_version(version):
    if version in {PLANNING, CONFIRMATION}:
        return semantic.PROTOCOL
    if version in {V6_PLANNING, V6_CONFIRMATION}:
        return "builder-semantic-extract-v6"
    if version in {V7_PLANNING, V7_CONFIRMATION}:
        return "builder-semantic-extract-v7"
    if version in {V8_PLANNING, V8_CONFIRMATION}:
        return "builder-semantic-extract-v8"
    if version in {V9_PLANNING, V9_CONFIRMATION}:
        return "builder-semantic-extract-v9"
    invalid()


def version_for(phase, protocol):
    if protocol == semantic.PROTOCOL:
        return PLANNING if phase == "planning" else CONFIRMATION
    if protocol == "builder-semantic-extract-v6":
        return V6_PLANNING if phase == "planning" else V6_CONFIRMATION
    if protocol == "builder-semantic-extract-v7":
        return V7_PLANNING if phase == "planning" else V7_CONFIRMATION
    if protocol == "builder-semantic-extract-v8":
        return V8_PLANNING if phase == "planning" else V8_CONFIRMATION
    if protocol == "builder-semantic-extract-v9":
        return V9_PLANNING if phase == "planning" else V9_CONFIRMATION
    invalid()


def source_kwargs(bound):
    return {
        "baseline": bound["baseline"],
        **(
            {"context": bound["context"]}
            if semantic_of(bound).PROTOCOL in {"builder-semantic-extract-v7", "builder-semantic-extract-v8", "builder-semantic-extract-v9"}
            else {}
        ),
    }


def provider_binding(protocol=semantic.PROTOCOL):
    config = ValidationConfig.from_env()
    return {
        "base_url": config.chat.base_url,
        "requested_model": config.chat.model,
        "expected_response_model": config.chat.expected_response_model or config.chat.model,
        "identity_kind": "mutable_remote_declaration",
        "max_output_tokens": 512,
        **(
            {
                "tool_choice": {
                    "type": "function",
                    "function": {"name": semantic_of({"extract_protocol": protocol}).native_function()["name"]},
                }
            }
            if protocol == "builder-semantic-extract-v9"
            else {}
        ),
    }


def canonical_fields(tenant, phase, protocol=semantic.PROTOCOL):
    selected = semantic_of({"extract_protocol": protocol})
    major = protocol.rsplit("-", 1)[-1]
    if phase not in {"planning", "confirmation"}:
        invalid()
    version = version_for(phase, protocol)
    config = {
        "managed_builder": {"protocol": INPUT, "phase": phase, "contract_digest": selected.contract_digest()},
        "tools": [t["name"] for t in tool_definitions(phase, protocol)],
        "data_class": "public",
        "budget": {"max_rounds": 4, "max_wall_s": 180, "max_total_tokens": 32768},
    }
    if protocol != semantic.PROTOCOL:
        config["managed_builder"]["extract_protocol"] = protocol
    if phase == "planning":
        config["managed_builder"]["provider"] = provider_binding(protocol)
    return {
        "agent_id": "platform-builder-" + hashlib.sha256((tenant + ":semantic-" + major + ":" + phase).encode()).hexdigest()[:32],
        "tenant_id": tenant,
        "version": version,
        "harness": HARNESS,
        "model_alias": "semantic-" + major + "-remote" if phase == "planning" else "semantic-" + major + "-confirmation-reader",
        "system_prompt": selected.extraction_instructions() if phase == "planning" else "Read only the original human confirmation result.",
        "config": config,
    }


def matches(agent):
    if getattr(agent, "harness", None) != HARNESS or getattr(agent, "version", None) not in VERSIONS:
        return False
    try:
        expected = canonical_fields(
            agent.tenant_id,
            "planning" if agent.version in {PLANNING, V6_PLANNING, V7_PLANNING, V8_PLANNING, V9_PLANNING} else "confirmation",
            protocol_of_version(agent.version),
        )
        return all(getattr(agent, k, None) == v for k, v in expected.items())
    except (ValueError, KeyError, TypeError):
        return False


def tool_definitions(phase, protocol=semantic.PROTOCOL):
    selected = semantic_of({"extract_protocol": protocol})
    empty = {"type": "object", "additionalProperties": False, "properties": {}, "required": []}
    if phase == "confirmation":
        return [
            {
                "name": "read_confirmation_result",
                "description": "Read the original human action under current authorization; no execution permission",
                "input_schema": empty,
            }
        ]
    return [
        {
            "name": "discover_current_semantic_context",
            "description": "Read fresh authorized original source and local target context",
            "input_schema": empty,
        },
        {
            "name": selected.native_function()["name"],
            "description": selected.native_function()["description"],
            "input_schema": selected.native_function()["parameters"],
        },
    ]


def assemble(agent):
    from runtime.assemble.assembler import Assembled

    if not matches(agent):
        invalid()
    phase = agent.config["managed_builder"]["phase"]
    tools = [ToolSpec(**t, data_class="public") for t in tool_definitions(phase, protocol_of_version(agent.version))]
    return Assembled(
        system_prompt=agent.system_prompt,
        tools=tools,
        skills=[],
        core_tool_limit=len(tools),
        report={"tools": [t.name for t in tools], "skills": [], "semantic_builder": deepcopy(agent.config["managed_builder"])},
        system_parts=[("system", agent.system_prompt)],
    )


def validate_binding(binding, *, tenant, subject):
    selected = semantic_of(binding)
    keys = {
        "protocol",
        "phase",
        "session_id",
        "turn_id",
        "operator_role",
        "bundle",
        "baseline",
        "context",
        "contract_digest",
        "confirmation",
    }
    if (
        type(binding) is not dict
        or set(binding) != keys | ({"extract_protocol"} if "extract_protocol" in binding else set())
        or binding["protocol"] != INPUT
        or binding["phase"] not in {"planning", "confirmation"}
        or binding["operator_role"] not in {"ADMIN", "TENANT_ADMIN", "PLATFORM_ADMIN"}
        or binding["contract_digest"] != selected.contract_digest()
    ):
        invalid()
    bundle = binding["bundle"]
    values = selected.baseline_values(bundle, binding["baseline"])
    scope = bundle["scope"]
    if (
        scope["tenant_id"] != tenant
        or subject != "human:" + scope["user_id"]
        or scope["session_id"] != binding["session_id"]
        or bundle["current_turn_id"] != binding["turn_id"]
    ):
        invalid()
    context = binding["context"]
    if (
        type(context) is not dict
        or context.get("session_id") != scope["session_id"]
        or context.get("agent_id") != scope["agent_id"]
        or context.get("version") != scope["version"]
        or context.get("tenant_id") != tenant
        or context.get("user_id") != scope["user_id"]
    ):
        invalid()
    if binding["phase"] == "planning" and binding["confirmation"] is not None:
        invalid()
    if selected.PROTOCOL in {"builder-semantic-extract-v7", "builder-semantic-extract-v8", "builder-semantic-extract-v9"}:
        selected.resource_catalog(bundle, context)
    if binding["phase"] == "confirmation":
        from runtime.execution.builder_confirmation_result_v1 import BINDINGS

        expected = binding["confirmation"]
        if (
            type(expected) is not dict
            or set(expected) != set(BINDINGS)
            or any(
                expected.get(k) != v
                for k, v in {
                    "tenant_id": tenant,
                    "user_id": scope["user_id"],
                    "session_id": scope["session_id"],
                    "turn_id": binding["turn_id"],
                    "agent_id": scope["agent_id"],
                    "version": scope["version"],
                }.items()
            )
        ):
            invalid()
    return values


async def load_binding(run_id, *, subject=None, tenant=None, terminal=False):
    async with db.SessionLocal() as s:
        run = await s.get(db.Run, run_id)
        stored = await s.get(db.RunInput, run_id)
        created = await s.get(db.RunEventRow, (run_id, 1))
        if (
            run is None
            or stored is None
            or created is None
            or created.type != "run.created"
            or (subject is not None and run.subject != subject)
            or (tenant is not None and run.tenant_id != tenant)
            or (not terminal and run.state not in {"submitted", "working"})
        ):
            invalid()
        agent = await s.scalar(
            select(db.AgentVersion).where(
                db.AgentVersion.agent_id == run.agent_id,
                db.AgentVersion.version == run.agent_version,
                db.AgentVersion.tenant_id == run.tenant_id,
            )
        )
        if agent is None or not matches(agent):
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
        binding = json.loads(messages[0]["content"])
        validate_binding(binding, tenant=run.tenant_id, subject=run.subject)
        expected = canonical_fields(run.tenant_id, binding["phase"], semantic_of(binding).PROTOCOL)
        if (
            agent.agent_id != expected["agent_id"]
            or run.agent_version != expected["version"]
            or run.model_alias != agent.model_alias
            or run.session_id != "semantic-builder:" + binding["session_id"]
            or any(
                created.payload.get(k) != v
                for k, v in {
                    "agent_id": run.agent_id,
                    "agent_version": run.agent_version,
                    "model_alias": run.model_alias,
                    "subject": run.subject,
                    "rollout": "managed-builder:" + binding["turn_id"],
                }.items()
            )
        ):
            invalid()
        return {
            "binding": binding,
            "run_id": run_id,
            "subject": run.subject,
            "tenant_id": run.tenant_id,
            "state": run.state,
            "agent_version": run.agent_version,
        }


async def observations(run_id):
    async with db.SessionLocal() as s:
        rows = (await s.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run_id).order_by(db.RunEventRow.seq))).all()
    requested, results = {}, []
    for row in rows:
        if row.type == "tool.requested":
            requested[row.payload["call_id"]] = row.payload["tool"]
        elif row.type == "tool.result":
            name = requested.get(row.payload.get("call_id"))
            if name is None:
                invalid()
            value = legacy_bridge._payload(row.payload.get("output"), row.payload.get("output_ref"), run_id)
            results.append({"name": name, "result": value})
    return results


def console_base():
    value = os.environ.get(
        "RUNTIME_BUILDER_CONSOLE_URL", os.environ.get("BUILDER_CONSOLE_CALLBACK_BASE_URL", "http://127.0.0.1:8083")
    ).rstrip("/")
    if urlsplit(value).hostname not in {"127.0.0.1", "localhost", "::1"}:
        invalid()
    return value


async def context_read(loaded, credential):
    bound = loaded["binding"]
    packet = {
        "protocol": "builder-semantic-source-request-v1",
        "purpose": "semantic-current-source",
        "direction": "request",
        "session_id": bound["session_id"],
        "turn_id": bound["turn_id"],
        "run_id": loaded["run_id"],
        "source_bundle_digest": sources.digest(bound["bundle"]),
        "contract_digest": bound["contract_digest"],
        "operator_role": bound["operator_role"],
    }
    proof = sign_packet(packet, tenant=loaded["tenant_id"], subject=loaded["subject"], session_id=bound["session_id"])
    async with httpx.AsyncClient(transport=_transport, timeout=30, follow_redirects=False) as client:
        response = await client.post(
            console_base() + "/builder/semantic/sessions/" + bound["session_id"] + "/turns/" + bound["turn_id"] + "/runtime-source",
            headers={
                "Authorization": "Bearer " + credential,
                "X-AI-User-Token": credential,
                "X-Console-User": loaded["subject"][6:],
                "X-Console-Tenant": loaded["tenant_id"],
                "X-Console-Role": bound["operator_role"],
                HEADER: proof,
            },
            json=packet,
        )
    if response.status_code != 200:
        invalid()
    value = response.json()
    verify_packet(
        response.headers.get(HEADER), value, tenant=loaded["tenant_id"], subject=loaded["subject"], session_id=bound["session_id"]
    )
    if value != {
        "protocol": "builder-semantic-source-response-v1",
        "purpose": "semantic-current-source",
        "direction": "response",
        "request": packet,
        "bundle": bound["bundle"],
        "baseline": bound["baseline"],
        "context": bound["context"],
    }:
        invalid()
    return value


async def execute(rc, tool, arguments, call_id):
    loaded = await load_binding(rc.run_id, subject=rc.gate.subject, tenant=rc.agent.tenant_id)
    bound = loaded["binding"]
    semantic = semantic_of(bound)
    await current_principal(rc.agent, rc.credential, rc.gate.subject)
    prior = await observations(rc.run_id)
    if bound["phase"] == "confirmation":
        if tool.name != "read_confirmation_result" or arguments != {} or prior:
            invalid()
        from runtime.execution.builder_confirmation_result_v1 import consume_signed_response

        expected = bound["confirmation"]
        body = {
            "child_run_id": rc.run_id,
            **{k: expected[k] for k in ("parent_run_id", "action_id", "payload_digest", "candidate_digest", "agent_id", "version")},
        }
        packet = {
            "protocol": "builder-confirmation-bridge-request-v1",
            "purpose": "confirmation-observation",
            "direction": "request",
            "session_id": bound["session_id"],
            "turn_id": bound["turn_id"],
            "operator_role": bound["operator_role"],
            "body": body,
        }
        async with httpx.AsyncClient(transport=_transport, timeout=30, follow_redirects=False) as client:
            response = await client.post(
                console_base() + "/builder/sessions/" + bound["session_id"] + "/confirmation-observation/" + bound["turn_id"],
                headers={
                    "Authorization": "Bearer " + rc.credential,
                    "X-AI-User-Token": rc.credential,
                    "X-Console-User": loaded["subject"][6:],
                    "X-Console-Tenant": loaded["tenant_id"],
                    "X-Console-Role": bound["operator_role"],
                    HEADER: sign_packet(packet, tenant=loaded["tenant_id"], subject=loaded["subject"], session_id=bound["session_id"]),
                },
                json=body,
            )
        if response.status_code != 200:
            invalid()
        return consume_signed_response(
            response.json(),
            proof=response.headers.get(HEADER),
            expected=expected,
            current_run_id=rc.run_id,
            operator_role=bound["operator_role"],
        )
    await context_read(loaded, rc.credential)
    if tool.name == "discover_current_semantic_context":
        if arguments != {} or prior:
            invalid()
        return {
            "protocol": "builder-semantic-current-context-v1",
            "source_bundle_digest": sources.digest(bound["bundle"]),
            "context_digest": sources.digest(bound["context"]),
            "planning_source": semantic.planning_source(bound["bundle"], **source_kwargs(bound)),
            "authorizes_actions": False,
        }
    if tool.name != semantic.native_function()["name"] or len(prior) != 1 or prior[0]["name"] != "discover_current_semantic_context":
        invalid()
    raw = RAW.pop(rc.run_id, None)
    if type(raw) is not dict:
        invalid()
    calls = raw["choices"][0]["message"]["tool_calls"]
    if (
        len(calls) != 1
        or calls[0]["function"]["name"] != tool.name
        or semantic.parse_model_arguments(calls[0]["function"]["arguments"]) != arguments
    ):
        invalid()
    result = semantic.bind_untrusted_extraction(bound["bundle"], arguments, **source_kwargs(bound))
    return {
        "protocol": semantic.PROTOCOL,
        "extraction": arguments,
        "binding": result,
        "raw_response": raw,
        "provider_identity": provider_binding(semantic.PROTOCOL),
        "authorizes_actions": False,
    }
