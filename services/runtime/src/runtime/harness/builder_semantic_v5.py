"""Explicit remote semantic planning through the ordinary platform tool loop."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from copy import deepcopy
from uuid import uuid4

import httpx

from ai_contract import DoneEvent, ErrorEvent, HarnessCapabilities, SessionHandle, TextEvent, ToolUseEvent, UsageEvent
from ai_contract import builder_human_sources_v1 as sources
from runtime.execution import builder_semantic_managed_v1 as managed
from runtime.llm.external_validation_v1 import ExternalValidationClient, ValidationConfig

_transport = None


class SemanticBuilderHarness:
    def __init__(self, decide=None):
        self._credentials = {}
        self._tasks = {}
        self._decide = decide
        self._native_sent = set()
        self._responses = {}

    def capabilities(self):
        return HarnessCapabilities(
            name=managed.HARNESS,
            version="semantic-builder-adapter-v1",
            transport="in-process",
            supports_native_resume=False,
            loop_owner="platform",
            can_resume_from_events=False,
            parallel_tool_calls=False,
        )

    async def open_session(self, spec):
        loaded = await managed.load_binding(spec.run_id, subject=spec.subject, tenant=spec.tenant_id)
        expected = managed.canonical_fields(spec.tenant_id, loaded["binding"]["phase"], managed.semantic_of(loaded["binding"]).PROTOCOL)
        if any(
            getattr(spec, k) != expected[v]
            for k, v in {
                "agent_id": "agent_id",
                "agent_version": "version",
                "model_alias": "model_alias",
                "system_prompt": "system_prompt",
            }.items()
        ):
            managed.invalid()
        return SessionHandle(session_id=spec.run_id, harness=managed.HARNESS)

    def bind_credential(self, session, credential):
        if type(credential) is not str or not credential:
            managed.invalid()
        self._credentials[session.session_id] = credential

    async def run_turn(self, session, turn, tools, skills, hooks):
        rid = session.session_id
        try:
            loaded = await managed.load_binding(rid)
            semantic = managed.semantic_of(loaded["binding"])
            credential = self._credentials.get(rid)
            if (
                not credential
                or skills
                or {t.name for t in tools} != {t["name"] for t in managed.tool_definitions(loaded["binding"]["phase"], semantic.PROTOCOL)}
            ):
                managed.invalid()
            prior = await managed.observations(rid)
            if not prior:
                tool = "read_confirmation_result" if loaded["binding"]["phase"] == "confirmation" else "discover_current_semantic_context"
                yield ToolUseEvent(call_id=uuid4().hex, tool_name=tool, input={})
                yield DoneEvent(run_id=rid, stop_reason="tool_use")
                return
            if loaded["binding"]["phase"] == "planning" and len(prior) == 1:
                if (
                    prior[0]["name"] != "discover_current_semantic_context"
                    or prior[0]["result"].get("protocol") != "builder-semantic-current-context-v1"
                    or rid in self._native_sent
                ):
                    managed.invalid()
                await managed.context_read(loaded, credential)
                self._native_sent.add(rid)

                async def choose():
                    config = ValidationConfig.from_env()
                    client = ExternalValidationClient(
                        config, transport=_transport, response_observer=lambda value: self._responses.update({rid: deepcopy(value)})
                    )
                    return await client.chat(
                        [
                            {"role": "system", "content": semantic.extraction_instructions()},
                            {"role": "user", "content": sources.canonical(prior[0]["result"]["planning_source"])},
                        ],
                        max_tokens=512,
                        enable_thinking=False,
                        tools=[{"type": "function", "function": semantic.native_function()}],
                        **(
                            {"tool_choice": managed.provider_binding(semantic.PROTOCOL)["tool_choice"]}
                            if semantic.PROTOCOL == "builder-semantic-extract-v9"
                            else {}
                        ),
                    )

                task = self._tasks[rid] = asyncio.create_task((self._decide or choose)())
                try:
                    async with asyncio.timeout(130):
                        raw = await task
                finally:
                    self._tasks.pop(rid, None)
                self._responses[rid] = deepcopy(raw)
                await managed.load_binding(rid)
                await managed.context_read(loaded, credential)
                usage = raw.get("usage")
                if (
                    type(usage) is not dict
                    or any(type(usage.get(k)) is not int or usage[k] < 0 for k in ("prompt_tokens", "completion_tokens"))
                    or usage["prompt_tokens"] == 0
                    or usage["completion_tokens"] == 0
                    or usage["completion_tokens"] > 512
                    or usage["prompt_tokens"] + usage["completion_tokens"] > 32768
                ):
                    raise ValueError("Native usage unavailable or outside frozen budget; usage is unknown")
                yield UsageEvent(input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"], model=raw.get("model"))
                calls = raw["choices"][0]["message"].get("tool_calls")
                if type(calls) is not list or len(calls) != 1 or calls[0]["function"]["name"] != semantic.native_function()["name"]:
                    managed.invalid()
                wire = semantic.parse_model_arguments(calls[0]["function"]["arguments"])
                semantic.bind_untrusted_extraction(loaded["binding"]["bundle"], wire, **managed.source_kwargs(loaded["binding"]))
                managed.RAW[rid] = raw
                yield ToolUseEvent(call_id=uuid4().hex, tool_name=calls[0]["function"]["name"], input=wire)
                yield DoneEvent(run_id=rid, stop_reason="tool_use")
                return
            result = prior[-1]["result"]
            expected_protocol = semantic.PROTOCOL if loaded["binding"]["phase"] == "planning" else "builder-confirmation-result-consumed-v1"
            if result.get("protocol") != expected_protocol:
                managed.invalid()
            yield TextEvent(
                delta=json.dumps(
                    {
                        "protocol": "builder-semantic-runtime-terminal-v1",
                        "phase": loaded["binding"]["phase"],
                        "authorizes_actions": False,
                        "result_digest": sources.digest(result),
                    },
                    ensure_ascii=False,
                )
            )
            yield DoneEvent(run_id=rid, stop_reason="end_turn")
            self._credentials.pop(rid, None)
            self._native_sent.discard(rid)
        except asyncio.CancelledError:
            self._credentials.pop(rid, None)
            self._native_sent.discard(rid)
            self._tasks.pop(rid, None)
            managed.RAW.pop(rid, None)
            yield DoneEvent(run_id=rid, stop_reason="cancelled")
        except (ValueError, KeyError, TypeError, IndexError, OSError, TimeoutError, httpx.HTTPError):
            self._credentials.pop(rid, None)
            self._native_sent.discard(rid)
            self._tasks.pop(rid, None)
            managed.RAW.pop(rid, None)
            yield ErrorEvent(code="BUILDER_SEMANTIC_RUNTIME_FAILED", message="Read the original semantic Run; do not retry automatically")
            yield DoneEvent(run_id=rid, stop_reason="error")

    async def interrupt(self, session, run_id):
        task = self._tasks.get(run_id)
        if task:
            task.cancel()
        self._credentials.pop(run_id, None)
        managed.RAW.pop(run_id, None)
        self._responses.pop(run_id, None)

    def response_evidence(self, session):
        return {
            "protocol": "builder-semantic-runtime-model-response-v1",
            "identity_kind": "mutable_remote_declaration",
            "raw_response": deepcopy(self._responses.get(session.session_id)),
            "qualification": "NOT_QUALIFIED",
            "usage_status": "reported" if isinstance((self._responses.get(session.session_id) or {}).get("usage"), dict) else "unknown",
        }

    async def resume(self, spec, events):
        raise ValueError("Unknown semantic runs are inspect-only; no automatic inference replay")


@asynccontextmanager
async def probe_factory(script):
    raise FileNotFoundError("Semantic Builder requires signed source and an owned Runtime Run")
    yield  # pragma: no cover
