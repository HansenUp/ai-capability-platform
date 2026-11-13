"""One native decision per original runner turn; tools stay in ToolBroker."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx

from ai_contract import DoneEvent, ErrorEvent, HarnessCapabilities, SessionHandle, TextEvent, ToolUseEvent, UsageEvent
from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_definition as definition
from runtime.execution import builder_managed_loop as contract
from runtime.execution import builder_managed_profiles as profiles
from runtime.execution import builder_run_failure_diagnostics as diagnostics


class ManagedBuilderHarness:
    def __init__(self, decide=None):
        self._decide = decide
        self._sessions = {}
        self._tasks = {}
        self._evidence = {}
        self._credentials = {}

    def capabilities(self):
        return HarnessCapabilities(
            name=definition.HARNESS,
            version=definition.VERSION,
            transport="in-process",
            supports_native_resume=False,
            loop_owner="platform",
            supports_subagents=False,
            can_resume_from_events=False,
            parallel_tool_calls=False,
        )

    async def open_session(self, spec):
        diagnostics.checkpoint(spec.run_id, "harness_open_binding")
        try:
            binding = await bridge.load_binding(spec.run_id, subject=spec.subject, tenant=spec.tenant_id, allow_submitted=True)
            selected = profiles.by_version(binding["agent_version"])
            if (
                spec.agent_id != definition.derive_id(spec.tenant_id)
                or spec.agent_version != selected.version
                or spec.model_alias != definition.MODEL_ALIAS
                or spec.system_prompt != selected.decision.SYSTEM
            ):
                bridge.invalid()
            self._sessions[spec.run_id] = (binding, contract.Budget(native_limit=profiles.native_call_limit(binding["agent_version"])))
            return SessionHandle(session_id=spec.run_id, harness=definition.HARNESS)
        except (ValueError, KeyError, TypeError, TimeoutError, OSError, httpx.HTTPError) as exc:
            diagnostics.capture(spec.run_id, exc)
            raise
        except Exception as exc:
            # Preserve Runner's existing error handling; retain only private stage metadata.
            diagnostics.capture(spec.run_id, exc)
            raise

    async def run_turn(self, session, turn, tools, skills, hooks):
        rid = session.session_id
        try:
            diagnostics.checkpoint(rid, "harness_binding")
            binding, budget = self._sessions[rid]
            credential = self._credentials.get(rid)
            if not credential:
                bridge.invalid()
            if skills or {tool.name for tool in tools} != {item["name"] for item in definition.tool_definitions(binding["agent_version"])}:
                bridge.invalid()
            await bridge.load_binding(rid, subject=binding["subject"], tenant=binding["tenant_id"])
            diagnostics.checkpoint(rid, "harness_authorization")
            await bridge.authorize_binding(binding, credential)
            diagnostics.checkpoint(rid, "harness_observations")
            decision = profiles.for_execution(binding["agent_version"]).decision
            trajectory_input = {}
            if binding["agent_version"] in {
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
                context = await bridge.observation_context(binding, validator=decision.check_call)
                observed = context["observations"]
                trajectory_input = {"trajectory": context["trajectory"]}
            else:
                observed = await bridge.observations(binding)
            if binding["agent_version"] in {"managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}:
                # The admitted full owned ledger is part of every native input;
                # never reconstruct human authority from display history.
                if type(binding.get("source_bundle")) is not dict:
                    bridge.invalid()
                trajectory_input["source_bundle"] = binding["source_bundle"]
            budget.start_native()
            remaining = contract.wall_seconds() - (time.monotonic() - budget.started)
            extra = (
                {"remaining_native_calls": budget.native_limit - budget.native_calls + 1}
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
                else {}
            )
            diagnostics.checkpoint(rid, "harness_build_input")
            body = decision.build_input(
                binding["plan_input"],
                observed,
                step=len(observed),
                remaining_tokens=contract.MAX_TOTAL_TOKENS - budget.tokens,
                remaining_seconds=max(1, int(remaining)),
                **extra,
                **trajectory_input,
            )
            choose = self._decide or decision.next_action
            diagnostics.checkpoint(rid, "harness_native")
            task = self._tasks[rid] = asyncio.create_task(choose(body))
            try:
                async with asyncio.timeout(remaining):
                    response = await task
            finally:
                self._tasks.pop(rid, None)
            diagnostics.checkpoint(rid, "harness_post_binding")
            await bridge.load_binding(rid, subject=binding["subject"], tenant=binding["tenant_id"])
            diagnostics.checkpoint(rid, "harness_post_authorization")
            await bridge.authorize_binding(binding, credential)
            diagnostics.checkpoint(rid, "harness_response")
            response = response.model_dump(mode="json") if hasattr(response, "model_dump") else response
            usage = response["usage"]
            budget.add_usage(usage["input_tokens"], usage["output_tokens"])
            evidence = contract.bounded_observation(response.get("evidence", {}))
            if any(key in evidence for key in ("raw_output", "credential", "token", "headers", "system_prompt")):
                bridge.invalid()
            self._evidence[rid] = {"protocol": "managed-builder-model-response-v1", "evidence": evidence}
            usage_event = UsageEvent(
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"],
                model=response.get("model", "managed-builder-planner"),
            )
            choice = response["decision"]
            if choice == "tool_call":
                diagnostics.checkpoint(rid, "harness_tool_call")
                validator = (
                    decision.check_call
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
                    else None
                )
                call = budget.start_tool(response["call"], validator=validator)
                yield ToolUseEvent(call_id=uuid4().hex, tool_name=call["name"], input=call["arguments"])
                yield usage_event
                self._evidence.pop(rid, None)
                yield DoneEvent(run_id=rid, stop_reason="tool_use")
                return
            diagnostics.checkpoint(rid, "harness_terminal")
            if choice == "finish":
                proposals = [
                    item["result"]
                    for item in observed
                    if item["tool_name"]
                    == (
                        "propose_selection"
                        if binding["agent_version"] in {"managed-builder-v17", "managed-builder-v18", "managed-builder-v19", "managed-builder-v20", "managed-builder-v21", "managed-builder-v22", "managed-builder-v24", "managed-builder-v25"}
                        else "propose_intent"
                    )
                ]
                if (
                    not proposals
                    or not isinstance(proposals[-1].get("candidate"), dict)
                    or proposals[-1].get("candidate_rejected") is True
                    or response.get("candidate_digest") != proposals[-1].get("candidate_digest")
                ):
                    bridge.invalid()
            if choice not in {"clarify", "refuse", "finish"}:
                bridge.invalid()
            # Structured terminal text is observed in real Run events, not a save.
            payload = {
                "protocol": "managed-builder-terminal-v1",
                "decision": choice,
                "question": response.get("question"),
                "reason_code": response.get("reason_code"),
                "candidate_digest": response.get("candidate_digest"),
                "evidence": response.get("evidence"),
                "executes_actions": False,
            }
            yield TextEvent(delta=json.dumps(payload, ensure_ascii=False, allow_nan=False))
            yield usage_event
            self._evidence.pop(rid, None)
            yield DoneEvent(run_id=rid, stop_reason="end_turn")
            self._sessions.pop(rid, None)
        except asyncio.CancelledError:
            self._evidence.pop(rid, None)
            self._sessions.pop(rid, None)
            yield DoneEvent(run_id=rid, stop_reason="cancelled")
        except (ValueError, KeyError, TypeError, TimeoutError, OSError, httpx.HTTPError) as exc:
            diagnostics.capture(rid, exc)
            self._evidence.pop(rid, None)
            self._sessions.pop(rid, None)
            yield ErrorEvent(code="BUILDER_MANAGED_LOOP_FAILED", message="Managed Builder stopped; read the original run")
            yield DoneEvent(run_id=rid, stop_reason="error")
        except Exception as exc:
            # Runner consumes escaped exceptions, so capture before that boundary.
            diagnostics.capture(rid, exc)
            raise

    async def interrupt(self, session, run_id):
        task = self._tasks.get(run_id)
        if task is not None:
            task.cancel()
        self._sessions.pop(run_id, None)
        self._credentials.pop(run_id, None)

    async def resume(self, spec, events):
        raise ValueError("Managed Builder unknown runs are read-only; no automatic model replay")

    def response_evidence(self, session):
        return contract.bounded_observation(self._evidence.get(session.session_id, {}))

    def bind_credential(self, session, credential):
        if not isinstance(credential, str) or not credential:
            bridge.invalid()
        self._credentials[session.session_id] = credential


@asynccontextmanager
async def probe_factory(script):
    # Generic probes have no signed Console delegation or current Runtime Run.
    # Do not fake native resume/platform permissions to make a probe green.
    raise FileNotFoundError("Managed Builder requires private signed admission and an owned Runtime Run")
    yield  # pragma: no cover
