"""临时 Runtime + 本地签名测试 IdP + Mock Harness；写工具仅使用无外部效果的替身。"""

import argparse
import base64
import json
import os
import sys
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from local_validation_env import fixture_egress
from verify_s10_node_control import port, wait_until


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--serve-seconds", type=int, default=1800)
    parser.add_argument("--token-ttl-seconds", type=int, default=1800)
    parser.add_argument("--r2-console", action="store_true")
    parser.add_argument("--r2-next", action="store_true")
    parser.add_argument("--r2-rag-faithfulness", action="store_true", help="Explicit offline claim entailment quality profile")
    parser.add_argument("--r2-rag-generative", action="store_true", help="Explicit offline generative RAG model profile")
    parser.add_argument("--r2-rag-neural", action="store_true", help="Explicit offline pretrained RAG model profile")
    parser.add_argument("--r2-rag", action="store_true", help="Explicit local synthetic indexed RAG profile")
    parser.add_argument("--r2-mainline", action="store_true", help="Disposable formal-quality UI mainline profile")
    parser.add_argument("--r2-governed-replay", action="store_true", help="Explicit local interactive/write quality replay")
    parser.add_argument("--builder-conversation", action="store_true", help="Explicit offline Builder planner profile")
    parser.add_argument("--builder-tools-profile", action="store_true", help="Opt-in real Gateway search with synthetic catalog/policy")
    parser.add_argument("--builder-skills-profile", action="store_true", help="Opt-in signed local Skill configuration fixture")
    parser.add_argument(
        "--r2-governed-draft", action="store_true", help="Local generation, interactive and synthetic write draft profile"
    )
    parser.add_argument("--r2-isolated-quality", action="store_true", help="Local real draft, read-only tool and TXT quality profile")
    parser.add_argument(
        "--console-closeout",
        action="store_true",
        help="Attach synthetic F11 fixture tables after real migrations in private temporary SQLite",
    )
    parser.add_argument("--browser-info", type=Path)
    parser.add_argument("--demo-no-migrations", action="store_true")
    parser.add_argument("--node-control-demo", action="store_true")
    parser.add_argument("--ticket-readonly-demo", action="store_true")
    parser.add_argument("--b3-read-demo", action="store_true")
    parser.add_argument("--analytics-readonly-demo", action="store_true")
    parser.add_argument("--order-groups-demo", action="store_true")
    parser.add_argument("--order-source-over-limit-demo", action="store_true")
    parser.add_argument("--order-daily-demo", action="store_true")
    parser.add_argument("--order-compare-demo", action="store_true")
    parser.add_argument("--order-amount-compare-demo", action="store_true")
    parser.add_argument("--section48-tools-profile", action="store_true")
    parser.add_argument("--section48-tools-agent")
    args = parser.parse_args()
    if not 60 <= args.serve_seconds <= 7320 or not 300 <= args.token_ttl_seconds <= 7620:
        parser.error("bounded private fixture lifetime and synthetic token TTL required")
    if args.serve and args.token_ttl_seconds < args.serve_seconds:
        parser.error("synthetic tokens must cover the private fixture lifetime")
    if args.builder_conversation:
        if not args.r2_governed_replay:
            parser.error("--builder-conversation requires --r2-governed-replay")
        os.environ["RUNTIME_BUILDER_PLANNER"] = "1"
    if args.builder_tools_profile and not args.builder_conversation:
        parser.error("--builder-tools-profile requires --builder-conversation")
    if args.section48_tools_profile and (not args.builder_tools_profile or not args.section48_tools_agent):
        parser.error("--section48-tools-profile requires signed Builder tools and a fixed synthetic agent")
    if args.builder_skills_profile and not args.builder_tools_profile:
        parser.error("--builder-skills-profile requires --builder-tools-profile")
    if args.r2_governed_replay:
        if not args.r2_governed_draft:
            parser.error("--r2-governed-replay requires --r2-governed-draft")
        os.environ["RUNTIME_GOVERNED_QUALITY"] = "1"
    if args.r2_governed_draft:
        if not args.r2_isolated_quality:
            parser.error("--r2-governed-draft requires --r2-isolated-quality")
        os.environ.update(RUNTIME_LOCAL_GENERATION="1", RUNTIME_DRAFT_INTERACTIVE="1", RUNTIME_DRAFT_WRITE="1")
    if args.r2_isolated_quality:
        if not args.r2_mainline:
            parser.error("--r2-isolated-quality requires --r2-mainline")
        os.environ.update(RUNTIME_DRAFT_REAL="1", RUNTIME_SYNTHETIC_TOOL_QUALITY="1")
    if args.r2_rag_faithfulness:
        if not args.r2_rag_generative:
            parser.error("--r2-rag-faithfulness requires --r2-rag-generative")
        os.environ["RUNTIME_RAG_FAITHFULNESS"] = "1"
    if args.r2_rag_generative:
        if not args.r2_rag_neural:
            parser.error("--r2-rag-generative requires --r2-rag-neural")
        os.environ["RUNTIME_RAG_GENERATIVE"] = "1"
    if args.r2_rag_neural:
        if not args.r2_rag:
            parser.error("--r2-rag-neural requires --r2-rag")
        os.environ["RUNTIME_RAG_NEURAL"] = "1"
    if args.r2_rag:
        if not args.r2_mainline:
            parser.error("--r2-rag requires --r2-mainline")
        os.environ["RUNTIME_SYNTHETIC_RAG"] = "1"
    if args.r2_mainline and not (args.serve and args.browser_info and args.r2_next and not args.demo_no_migrations):
        parser.error("--r2-mainline requires --serve, --browser-info, --r2-next and real migrations")
    if args.console_closeout and not (args.serve and args.browser_info and args.r2_next):
        parser.error("--console-closeout requires --serve, --browser-info and --r2-next")
    if args.r2_next:
        args.r2_console = True
    if args.order_amount_compare_demo and not args.order_compare_demo:
        parser.error("amount comparison requires comparison profile")
    if args.order_compare_demo and not args.order_groups_demo:
        parser.error("comparison requires isolated grouping profile")
    if args.order_daily_demo and not args.order_groups_demo:
        parser.error("daily source requires isolated grouping profile")
    if args.order_source_over_limit_demo and not args.order_groups_demo:
        parser.error("over-limit source requires isolated grouping profile")
    if args.order_groups_demo and not args.analytics_readonly_demo:
        parser.error("order groups requires isolated analytics demo")
    if args.analytics_readonly_demo and not args.ticket_readonly_demo:
        parser.error("analytics requires isolated readonly demo")
    if args.b3_read_demo and not args.ticket_readonly_demo:
        parser.error("--b3-read-demo requires --ticket-readonly-demo")
    if args.browser_info and (not args.serve or args.browser_info.exists()):
        parser.error("--browser-info requires --serve and a new output path")
    if args.ticket_readonly_demo and not args.demo_no_migrations:
        parser.error("--ticket-readonly-demo requires --demo-no-migrations")
    if args.demo_no_migrations and not (args.serve and args.browser_info):
        parser.error("--demo-no-migrations requires --serve and --browser-info")
    if args.r2_mainline:
        # Explicit one-case synthetic acceptance policy, never a deployment default.
        os.environ.update({"QUALITY_MIN_ITEMS": "1", "QUALITY_MIN_PASS_RATE": "1", "EVAL_MIN_ITEMS": "1", "EVAL_MIN_PASS_RATE": "1"})
    cancel_fault_enabled = os.environ.get("R2_BUILDER_CANCEL_FAULT", "0")
    if cancel_fault_enabled not in {"0", "1"}:
        parser.error("Invalid private cancel fault fixture flag")
    if cancel_fault_enabled == "1" and not (
        args.serve and args.browser_info and args.builder_conversation
        and os.environ.get("RUNTIME_BUILDER_MANAGED") == "1"
        and os.environ.get("BUILDER_MANAGED_RUNTIME") == "1"
    ):
        parser.error("Cancel fault fixture requires explicit managed conversation serve profile")
    temporary = Path(tempfile.mkdtemp(prefix="s12-workbench-"))
    allowed_ports: set[int] = set()
    if args.demo_no_migrations:
        os.umask(0o077)

        def demo_audit(event, values):
            if event in {"subprocess.Popen", "os.system"}:
                raise RuntimeError("Demo forbids child tool processes")
            if event == "socket.connect":
                address = values[1]
                if not isinstance(address, tuple) or address[0] != "127.0.0.1" or address[1] not in allowed_ports:
                    raise RuntimeError("Demo forbids external service connections")
            if event == "socket.getaddrinfo" and values[0] not in {"127.0.0.1", "localhost", "::1"}:
                raise RuntimeError("Demo forbids external DNS resolution")

        sys.addaudithook(demo_audit)

        from alembic import command

        def forbidden_migration(*args, **kwargs):
            raise RuntimeError("Demo forbids Alembic migrations")

        command.upgrade = forbidden_migration
        command.downgrade = forbidden_migration
        command.stamp = forbidden_migration
    os.environ.update(
        DATABASE_URL=f"sqlite+aiosqlite:///{temporary}/runtime.db",
        WORKSPACE_DIR=str(temporary / "workspaces"),
        RUNTIME_ENV="dev",
        RUNTIME_ROLE="all",
        HARNESS="mock",
        CONFIDENTIAL_MODEL_ALIASES="f4-synthetic-only" if "--demo-no-migrations" in sys.argv else "",
        ISOLATED_CONVERSATIONS="1" if args.demo_no_migrations or args.r2_isolated_quality else "0",
        AUTH_REQUIRED="true",
        RUNTIME_ADMIN_ENABLED="true",
        CONSOLE_URL="",
        REDIS_URL="",
        TOOL_DISPATCH="local",
        OTEL_SDK_DISABLED="false",
        OTEL_EXPORTER_OTLP_ENDPOINT="",
        OTEL_EXPORTER_OTLP_TRACES_ENDPOINT="",
        JWKS_URL="http://idp.test/realms/ai-platform/protocol/openid-connect/certs",
        JWT_ISSUER="http://idp.test/realms/ai-platform",
        JWT_AUDIENCE="ai-runtime",
        EGRESS_ALLOWLIST=fixture_egress(os.environ),
    )
    if args.r2_console:
        import secrets

        os.environ.update(
            RUNTIME_DRAFT_DEBUG="1",
            CONSOLE_DRAFT_DEBUG="1",
            DRAFT_DEBUG_CONSOLE_SECRET=secrets.token_urlsafe(48),
            CONSOLE_LIFECYCLE_BATCHES="1",
            RUNTIME_AGENT_ACCESS="1",
            CONSOLE_VISIBILITY_RUNTIME_SYNC="1",
            RUNTIME_LOCAL_SCHEDULES="1",
            RUNTIME_LOCAL_APPROVAL_WAIT_SECONDS="120",
        )
    if args.r2_next:
        os.environ["RUNTIME_RESOURCE_MOUNTS"] = "1"
    if args.demo_no_migrations:
        os.environ["CONFIDENTIAL_MODEL_ALIASES"] = "synthetic-sales,synthetic-analytics,f4-synthetic-only"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/runtime/tests"))
    import runtime_policy_stub
    import uvicorn
    from test_auth import IdP

    from ai_contract import DoneEvent, TextEvent, ToolUseEvent, UsageEvent
    from runtime import credentials
    from runtime.api import auth
    from runtime.guard import gate
    from runtime.harness import registry
    from runtime.harness.mock import MockHarness
    from runtime.loop import toolbroker
    from runtime.main import app
    from runtime.state import db

    def fresh_schema(module, name):
        async def initialize():
            target = temporary / name
            if module.engine.url.get_backend_name() != "sqlite" or module.engine.url.database != str(target) or target.exists():
                raise RuntimeError("Demo schema initialization requires a new private temporary SQLite file")
            async with module.engine.begin() as connection:
                await connection.run_sync(module.Base.metadata.create_all)
                if module is db and args.demo_no_migrations:
                    from runtime.api import isolated_policies, isolated_views

                    await connection.run_sync(isolated_views.Base.metadata.create_all)
                    from runtime.api import isolated_datasets

                    await connection.run_sync(isolated_datasets.Base.metadata.create_all)
                    await connection.run_sync(isolated_policies.Base.metadata.create_all)
                    from runtime.api import isolated_a2a

                    await connection.run_sync(isolated_a2a.Metadata.metadata.create_all)
                    from runtime.api import isolated_observe

                    await connection.run_sync(isolated_observe.Metadata.metadata.create_all)
                    from runtime.api import isolated_im

                    await connection.run_sync(isolated_im.Metadata.metadata.create_all)
            if module is db and args.browser_info:
                import hashlib
                from datetime import UTC, datetime

                from runtime.api.auth import Principal
                from runtime.api.workbench import binding

                principal = Principal(subject="human:pagination", tenant_id="default", auth_method="user")
                scope = binding(principal)["scope_id"]
                async with db.SessionLocal() as session:
                    for index in range(25):
                        cid = str(uuid.UUID(int=1000 + index))
                        session.add(
                            db.Conversation(
                                conversation_id=cid,
                                scope_id=scope,
                                tenant_id="default",
                                subject=principal.subject,
                                agent_id="s12-workbench",
                            )
                        )
                        session.add(
                            db.Run(
                                run_id=f"run_pagination_{index:04d}",
                                tenant_id="default",
                                subject=principal.subject,
                                agent_id="s12-workbench",
                                agent_version="1",
                                model_alias="default-chat",
                                session_id=str(uuid.UUID(int=1000)),
                                state="completed",
                                last_seq=0,
                                created_at=datetime(2026, 1, 1, tzinfo=UTC),
                            )
                        )
                        content = json.dumps(
                            {
                                "protocol": "isolated-continuation-v1",
                                "question": "SYNTHETIC HISTORY ONLY",
                                "selected_history": [],
                                "synthetic_attachments": [],
                            },
                            sort_keys=True,
                        )
                        session.add(
                            db.ContinuationInput(
                                attempt_id=str(uuid.uuid4()),
                                conversation_id=str(uuid.UUID(int=1000)),
                                run_id=f"run_pagination_{index:04d}",
                                question="SYNTHETIC HISTORY ONLY",
                                selected_run_ids=[],
                                composed=content,
                                digest=hashlib.sha256(content.encode()).hexdigest(),
                            )
                        )
                    await session.commit()

        return initialize

    if args.demo_no_migrations:
        import runtime.main as runtime_main

        runtime_main.init_db = fresh_schema(db, "runtime.db")

    class WorkbenchScenario(MockHarness):
        def __init__(self):
            super().__init__()
            self.runs = {}
            self.specs = {}

        async def open_session(self, spec):
            session = await super().open_session(spec)
            self.runs[session.session_id] = spec.run_id
            self.specs[session.session_id] = spec
            return session

        async def resume(self, spec, events):
            session = await super().resume(spec, events)
            self.runs[session.session_id] = spec.run_id
            self.specs[session.session_id] = spec
            return session

        async def run_turn(self, session, turn, tools, skills, hooks):
            user_index = max((index for index, row in enumerate(turn.messages) if row.get("role") == "user"), default=-1)
            content = turn.messages[user_index].get("content") if user_index >= 0 else ""
            if args.r2_next and content == "R2_RESOURCE_ASSERT_CONTEXT":
                import hashlib

                prompt = self.specs[session.session_id].system_prompt
                yield TextEvent(
                    delta=json.dumps(
                        {
                            "synthetic": True,
                            "system_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                            "knowledge_marker_seen": "R2_KNOWLEDGE_MARKER" in prompt,
                            "dataset_marker_seen": "R2_DATASET_MARKER" in prompt,
                        }
                    )
                )
                yield UsageEvent(input_tokens=0, output_tokens=0)
                yield DoneEvent(run_id=session.session_id, stop_reason="end_turn")
                return
            if args.analytics_readonly_demo and content in {
                "SYNTHETIC_ORDER_SUMMARY",
                "SYNTHETIC_ORDER_INCOMPLETE",
                "SYNTHETIC_ORDER_EMPTY",
            }:
                results = [
                    row for row in turn.messages[user_index + 1 :] if row.get("role") == "tool" and row.get("call_id") == "orders-read"
                ]
                if not results:
                    day = {"SYNTHETIC_ORDER_SUMMARY": 1, "SYNTHETIC_ORDER_INCOMPLETE": 2, "SYNTHETIC_ORDER_EMPTY": 3}[content]
                    yield ToolUseEvent(
                        call_id="orders-read",
                        tool_name="analytics.orders",
                        input={"since": f"2026-10-{day:02}T00:00:00Z", "until": f"2026-10-{day + 1:02}T00:00:00Z"},
                    )
                else:
                    out = results[-1].get("content")
                    text = "模拟经营查询不可用，未生成成功指标。"
                    if isinstance(out, dict) and out.get("profile") == "synthetic-order-metrics-v1" and out.get("complete") is True:
                        text = (
                            f"模拟经营摘要：当前创建窗口订单数 {out['order_count']}；按读取时状态统计，金额按币种查看工具指标，不代表收入。"
                        )
                    yield TextEvent(delta=text)
                yield UsageEvent(input_tokens=0, output_tokens=0)
                yield DoneEvent(run_id=self.runs[session.session_id], stop_reason="end_turn" if results else "tool_use")
                return
            if args.demo_no_migrations and content in {"SYNTHETIC_SALES_SUMMARY", "SYNTHETIC_SALES_EMPTY", "SYNTHETIC_SALES_FAILURE"}:
                from sales_readonly_fixture import summary

                results = [
                    row for row in turn.messages[user_index + 1 :] if row.get("role") == "tool" and row.get("call_id") == "sales-read"
                ]
                if not results:
                    query = (
                        {}
                        if content == "SYNTHETIC_SALES_SUMMARY"
                        else {"q": "SYNTHETIC-FAIL" if content == "SYNTHETIC_SALES_FAILURE" else "NO-MATCH"}
                    )
                    yield ToolUseEvent(call_id="sales-read", tool_name="crm.opportunity.search", input=query)
                else:
                    yield TextEvent(delta=summary(results[-1].get("content")))
                yield UsageEvent(input_tokens=0, output_tokens=0)
                yield DoneEvent(run_id=self.runs[session.session_id], stop_reason="end_turn" if results else "tool_use")
                return
            if args.ticket_readonly_demo and content in {"SYNTHETIC_TICKET_SUMMARY", "SYNTHETIC_TICKET_FAILURE"}:
                results = [
                    row for row in turn.messages[user_index + 1 :] if row.get("role") == "tool" and row.get("call_id") == "ticket-read"
                ]
                if not results:
                    ticket_id = "SYNTHETIC-1" if content == "SYNTHETIC_TICKET_SUMMARY" else "SYNTHETIC-FAIL"
                    yield ToolUseEvent(call_id="ticket-read", tool_name="ticket.get", input={"id": ticket_id})
                else:
                    output = results[-1].get("content")
                    if (
                        isinstance(output, dict)
                        and set(output) == {"id", "title", "status"}
                        and all(isinstance(output[key], str) for key in ("id", "title", "status"))
                    ):
                        yield TextEvent(delta=f"模拟工单摘要：{output['id']} / {output['title']} / {output['status']}")
                    else:
                        yield TextEvent(delta="模拟工单查询不可用，未生成摘要。")
                yield UsageEvent(input_tokens=0, output_tokens=0)
                yield DoneEvent(run_id=self.runs[session.session_id], stop_reason="tool_use" if not results else "end_turn")
                return
            if content == "S12_E2E_CREDENTIAL_EXPIRY":
                results = [row for row in turn.messages[user_index + 1 :] if row.get("role") == "tool"]
                if not results:
                    run_id = self.runs[session.session_id]
                    async with db.SessionLocal() as stored:
                        run = await stored.get(db.Run, run_id)
                        assert run is not None
                        await credentials.store_credential(stored, run_id, run.subject, tokens["expired_alice"])
                        await stored.commit()
                    yield ToolUseEvent(call_id="expiry-answer", tool_name="request_user_input", input={"prompt": "合成过期恢复前置回答"})
                else:
                    yield TextEvent(delta="S12 同发起人凭据刷新完成：同 Run，无外部效果。")
                yield UsageEvent(input_tokens=0, output_tokens=0)
                yield DoneEvent(run_id=self.runs[session.session_id], stop_reason="tool_use" if not results else "end_turn")
                return
            if content != "S12_E2E_APPROVAL_THEN_INPUT":
                async for event in super().run_turn(session, turn, tools, skills, hooks):
                    yield event
                return
            results = [row for row in turn.messages[user_index + 1 :] if row.get("role") == "tool"]
            if not results:
                yield ToolUseEvent(call_id="synthetic-write", tool_name="ticket.close_batch", input={"ids": ["SYNTHETIC-E2E"]})
            elif len(results) == 1:
                yield ToolUseEvent(
                    call_id="synthetic-answer",
                    tool_name="request_user_input",
                    input={
                        "prompt": "补充合成工单 ID",
                        "schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
                    },
                )
            else:
                yield TextEvent(delta="S12 自动端到端完成：仅合成工具，无外部效果。")
            yield UsageEvent(input_tokens=0, output_tokens=0)
            yield DoneEvent(run_id=session.session_id, stop_reason="tool_use" if len(results) < 2 else "end_turn")

    registry.register("mock", WorkbenchScenario())
    if args.r2_isolated_quality:
        # Only this explicit disposable profile changes synthetic catalog labels.
        from runtime.assemble.assembler import LOCAL_TOOLS

        for name in (("ticket.search", "ticket.get", "ticket.close_batch") if args.r2_governed_draft else ("ticket.search", "ticket.get")):
            LOCAL_TOOLS[name] = LOCAL_TOOLS[name].model_copy(update={"data_class": "public"})

    section48_tools_info = None
    provider = IdP()
    auth.set_transport_for_tests(provider.transport())
    gate.set_policy_transport_for_tests(runtime_policy_stub.transport())
    writes: list[str] = []

    async def synthetic(tool, arguments, dry_run=False):
        if args.r2_isolated_quality and tool.name in {"ticket.search", "ticket.get"}:
            if dry_run:
                raise RuntimeError("Read-only quality fixture does not simulate writes")
            return {"simulation": True, "external_effect": False, "tool": tool.name, "input": arguments}
        if args.ticket_readonly_demo:
            if tool.name != "ticket.get" or dry_run or arguments not in ({"id": "SYNTHETIC-1"}, {"id": "SYNTHETIC-FAIL"}):
                raise RuntimeError("Readonly demo rejects non-allowlisted tools and arguments")
            from mcp_ticket.auth import Identity
            from mcp_ticket.synthetic_http import ReadDenied, ReadUnavailable, SyntheticCaller, SyntheticHttpTicketAdapter
            from mcp_ticket.tools import GetIn

            def ticket_service(request):
                if request.url.path.endswith("SYNTHETIC-FAIL"):
                    return httpx.Response(503)
                return httpx.Response(
                    200,
                    json={
                        "id": "SYNTHETIC-1",
                        "tenant": "demo",
                        "title": "设备无法连接",
                        "status": "open",
                        "priority": None,
                        "category": None,
                        "owner": "synthetic",
                        "requester": "synthetic",
                        "description": "不应进入模型的合成说明",
                        "records": [],
                        "records_truncated": False,
                        "customer_feedback": None,
                        "created_at": "synthetic",
                        "updated_at": "synthetic",
                        "closed_at": None,
                    },
                )

            adapter = SyntheticHttpTicketAdapter(httpx.MockTransport(ticket_service))
            caller = SyntheticCaller(Identity(sub="demo-user", tenant="demo", act_verified=True), "synthetic-demo-token")
            try:
                return adapter.get(GetIn(id=arguments["id"]), caller)
            except (ReadDenied, ReadUnavailable):
                return {"error": "synthetic ticket unavailable"}
        if dry_run:
            return {
                "impact_preview": {"objects": [{"id": str(i), "action": "close"} for i in arguments.get("ids", [])], "simulation": True}
            }
        writes.append(tool.name)
        return {"simulation": True, "external_effect": False}

    toolbroker._dev_execute = synthetic
    if args.b3_read_demo:
        import b3_read_fixture

        b3_read_fixture.install(provider, synthetic)
    if args.demo_no_migrations and not args.ticket_readonly_demo:
        import f4_query_fixture

        f4_query_fixture.install(provider, temporary)
    if args.demo_no_migrations:
        import sales_readonly_fixture

        sales_readonly_fixture.install()
    if args.analytics_readonly_demo:
        import order_metrics_fixture

        order_metrics_fixture.install(
            provider,
            temporary,
            group_demo=args.order_groups_demo,
            source_over_limit=args.order_source_over_limit_demo,
            daily_demo=args.order_daily_demo,
            compare_demo=args.order_compare_demo,
            amount_compare_demo=args.order_amount_compare_demo,
        )
    selected_port = port()
    allowed_ports.add(selected_port)
    if args.console_closeout and not args.demo_no_migrations:
        from runtime.api import isolated_datasets, isolated_evaluations

        app.include_router(isolated_datasets.router)
        app.include_router(isolated_evaluations.router)
    if args.demo_no_migrations:
        from runtime.api import isolated_policies, isolated_views

        app.state.isolated_views = isolated_views.ENABLED
        app.include_router(isolated_views.router)
        from runtime.api import isolated_datasets

        app.include_router(isolated_datasets.router)
        from runtime.api import isolated_evaluations

        app.include_router(isolated_evaluations.router)
        app.state.isolated_policies = isolated_policies.ENABLED
        app.include_router(isolated_policies.router)
        from runtime.api import isolated_discovery

        async def synthetic_visibility(tenant):
            return {
                "tenant": tenant,
                "revision": 1,
                "rules": [{"agent_id": "s12-workbench", "groups": [], "roles": [], "allowlist": ["human:alice"]}]
                if tenant == "default"
                else [],
            }

        app.state.isolated_discovery = isolated_discovery.ENABLED
        app.state.isolated_visibility_reader = synthetic_visibility
        app.include_router(isolated_discovery.router)
        from runtime.api import isolated_a2a

        app.state.isolated_a2a = isolated_a2a.ENABLED
        app.include_router(isolated_a2a.router)
        from runtime.api import isolated_mcp

        app.state.isolated_mcp = isolated_mcp.ENABLED
        app.include_router(isolated_mcp.router)
        from runtime.api import isolated_observe
        from runtime.api.auth import settings as auth_settings

        app.state.isolated_observe = isolated_observe.ENABLED
        app.state.isolated_observe_bindings = {(auth_settings.jwt_issuer, "observe-test", "reporter"): ("default", "s12-workbench")}
        app.include_router(isolated_observe.router)
        import secrets

        from runtime.api import isolated_im

        app.state.isolated_im = isolated_im.ENABLED
        app.state.isolated_im_sources = {(auth_settings.jwt_issuer, "im-test", "im-source"): ("demo-app", "demo-org", "default")}
        app.state.isolated_im_bindings = {
            ("dingtalk", "demo-app", "demo-org", name): ("default", f"human:{name}", 1) for name in ("alice", "bob")
        }
        app.state.isolated_im_digest_key = secrets.token_bytes(32)
        app.include_router(isolated_im.router)

    tokens = {
        name: provider.token({"sub": name, "exp": int(time.time()) + args.token_ttl_seconds})
        for name in ["alice", "bob", "pagination", "dataset_admin", "dataset_unassigned"]
    }
    if args.r2_next:
        tokens["resource_admin"] = provider.token(
            {"sub": "resource-admin", "realm_access": {"roles": ["platform-admin"]}, "exp": int(time.time()) + args.token_ttl_seconds}
        )
    tokens["im_source"] = provider.token({"sub": "im-source", "client_id": "im-test", "exp": int(time.time()) + args.token_ttl_seconds})
    # Browser expiry acceptance must precede the demo context's 28-minute reset.
    # These remain the same signed fixture subjects and permissions.
    tokens["im_source_short_lived"] = provider.token({"sub": "im-source", "client_id": "im-test", "exp": int(time.time()) + 120})
    tokens["alice_short_lived"] = provider.token({"sub": "alice", "exp": int(time.time()) + 120})
    for name, roles in [
        ("policy_maintainer", ["data-policy-maintainer"]),
        ("policy_reviewer_a", ["data-policy-reviewer"]),
        ("policy_reviewer_b", ["data-policy-reviewer"]),
        ("view_maintainer", ["data-view-maintainer"]),
        ("view_reviewer_a", ["data-view-reviewer"]),
        ("view_reviewer_b", ["data-view-reviewer"]),
    ]:
        tokens[name] = provider.token({"sub": name, "realm_access": {"roles": roles}, "exp": int(time.time()) + args.token_ttl_seconds})
    tokens["alice_fresh"] = provider.token({"sub": "alice", "exp": int(time.time()) + args.token_ttl_seconds, "jti": uuid.uuid4().hex})
    tokens["foreign"] = provider.token({"sub": "foreign", "tenant": "s12-foreign", "exp": int(time.time()) + args.token_ttl_seconds})
    tokens["expired_alice"] = provider.token({"sub": "alice", "exp": int(time.time()) - 120})
    tokens["feedback_admin"] = provider.token(
        {"sub": "feedback-reader", "realm_access": {"roles": ["platform-admin"]}, "exp": int(time.time()) + args.token_ttl_seconds}
    )
    tokens["observe_reporter"] = provider.token({"sub": "reporter", "client_id": "observe-test", "exp": int(time.time()) + args.token_ttl_seconds})
    tokens["observe_foreign_admin"] = provider.token(
        {"sub": "reader", "tenant": "observe-foreign", "realm_access": {"roles": ["platform-admin"]}, "exp": int(time.time()) + args.token_ttl_seconds}
    )
    if args.browser_info:
        import owner_browser_fixture

        tokens.update(owner_browser_fixture.tokens(provider))
        for name in ("alice", "bob"):
            tokens["alert_" + name] = provider.token(
                {
                    "sub": name,
                    "aud": "console-owner-test",
                    "azp": "console-test",
                    "identity_type": "user",
                    "nbf": int(time.time()) - 1,
                    "exp": int(time.time()) + args.token_ttl_seconds,
                    "realm_access": {"roles": ["alert-admin"]},
                }
            )
    if args.r2_next:
        # A local HTTP transport exercises the real LiteLLMHarness and atomic guard,
        # with no provider calls or external model service.
        from model_pin_fixture import PinFixture

        from runtime import llm

        model_fixture = PinFixture({"r2-fixed-model": "synthetic/model-version-1"})
        tokens["r2_model_pin"] = model_fixture.pin("r2-fixed-model")

        def model_contract(request):
            if request.url.path == "/model/info":
                return httpx.Response(200, json=model_fixture.info())
            body = json.loads(request.content)
            try:
                captured = model_fixture.routes.capture(
                    body, request.headers.get("X-Model-Version-Pin"), request.headers.get("X-Model-Version-Protocol")
                )
            except ValueError:
                return httpx.Response(409, json={"error": "synthetic atomic model pin rejected"})
            prompt = "\n".join(str(message.get("content", "")) for message in body.get("messages", []) if message.get("role") == "system")
            content = json.dumps(
                {
                    "synthetic": True,
                    "provider_model": captured.provider_model,
                    "knowledge_marker_seen": "R2_KNOWLEDGE_MARKER" in prompt,
                    "dataset_marker_seen": "R2_DATASET_MARKER" in prompt,
                }
            )
            if body.get("stream"):
                chunk = {"model": captured.provider_model, "choices": [{"delta": {"content": content}, "finish_reason": "stop"}]}
                return httpx.Response(
                    200, text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n", headers={"Content-Type": "text/event-stream"}
                )
            return httpx.Response(
                200, json={"model": captured.provider_model, "choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
            )

        llm.set_transport_for_tests(httpx.MockTransport(model_contract), max_retries=0)
    token_file = temporary / "tokens.json"
    token_file.write_text(json.dumps(tokens))
    token_file.chmod(0o600)
    admin = provider.token({"realm_access": {"roles": ["platform-admin"]}})
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=selected_port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{selected_port}"
    console_server = None
    console_thread = None
    console_base = None
    feedback_server = None
    feedback_thread = None
    feedback_info = None
    feedback_methods = []
    cancel_fault_gate = None
    cancel_fault_info = None
    try:
        wait_until(lambda: httpx.get(f"{base}/healthz", trust_env=False).status_code == 200)
        if args.browser_info:
            os.environ.update(
                CONSOLE_ENV="dev",
                CONSOLE_EVAL_GATE="flag",
                CONSOLE_DATABASE_URL=f"sqlite+aiosqlite:///{temporary}/console.db",
                RUNTIME_ADMIN_URL=base,
                CONSOLE_CLIENT_SECRET=uuid.uuid4().hex,
                CONSOLE_OIDC_TOKEN_URL=os.environ["JWT_ISSUER"] + "/protocol/openid-connect/token",
            )
            # 外部自建网关（CONSOLE_GATEWAY_URL 指向夹具外的 capability-gateway，GATEWAY_ENV=dev）按终端
            # 用户令牌鉴权，不需要服务凭据；显式关闭 Console→网关的服务令牌换取，避免向夹具内不可达的
            # IdP 端点取令牌（那会让每次网关调用都 502）。网关仍自行校验/授权，不放宽任何鉴权。
            if os.environ.get("CONSOLE_GATEWAY_URL"):
                os.environ["CONSOLE_GATEWAY_TOKEN_URL"] = ""
            from console_api import runtime_client
            from console_api.main import app as console_app
            if os.environ.get("RUNTIME_BUILDER_MANAGED") == "1":
                import builder_managed_browser_fixture

                builder_managed_browser_fixture.install(console_app)

                if cancel_fault_enabled == "1":
                    from builder_cancel_fault_fixture import FaultGate, PerRPCFaultTransport, create_owner_directory
                    from builder_cancel_owner_control_fixture import OWNER_HEADER, OWNER_PATH, install as install_cancel_owner
                    from console_api import builder_managed_client

                    owner_directory = temporary.resolve() / "builder-cancel-fault-owner"
                    create_owner_directory(owner_directory)
                    cancel_fault_gate = FaultGate(owner_directory, fixture_opt_in=True)
                    install_cancel_owner(console_app, cancel_fault_gate, fixture_opt_in=True)
                    builder_managed_client._transport = PerRPCFaultTransport(cancel_fault_gate)
                    cancel_fault_info = {
                        "enabled": True, "owner_directory": str(owner_directory),
                        "owner_path": OWNER_PATH, "owner_header": OWNER_HEADER,
                        "purpose": "one exact original cancel nondelivery; never a fake Runtime reply",
                    }

            if args.builder_tools_profile:
                import builder_tools_browser_fixture

                builder_tools_browser_fixture.install(provider, args.token_ttl_seconds)
                if args.section48_tools_profile:
                    import section48_tools_browser_fixture

                    section48_tools_info = section48_tools_browser_fixture.install(console_app, provider, args.token_ttl_seconds, args.section48_tools_agent)
                if args.builder_skills_profile:
                    import builder_skills_browser_fixture

                    builder_skills_browser_fixture.install(temporary)

            if args.demo_no_migrations:
                import console_api.main as console_main
                from console_api import db as console_db

                console_main.init_db = fresh_schema(console_db, "console.db")

            owner_browser_fixture.configure(provider)
            if args.demo_no_migrations:
                import f7_node_fixture

                from console_api.isolated_alerts import Store

                if args.node_control_demo:
                    f7_node_fixture.configure(console_app)

                console_app.state.isolated_alert_store = Store()
                console_app.state.isolated_alert_store.observe("default", "synthetic-alert", "synthetic-heartbeat-1", 1, "abnormal")

            service_token = provider.token(
                {
                    "sub": "sa-console",
                    "azp": "console-api",
                    "client_id": "console-api",
                    "preferred_username": "service-account-console-api",
                    "realm_access": {"roles": ["platform-admin"]},
                    "exp": int(time.time()) + args.token_ttl_seconds,
                }
            )
            runtime_client.RUNTIME_ADMIN_URL = base
            runtime_client.TOKEN_URL = base + "/__unused_fixture_token" if args.r2_console else os.environ["CONSOLE_OIDC_TOKEN_URL"]
            runtime_client._token = (service_token, time.monotonic() + args.token_ttl_seconds - 100)
            console_port = port()
            allowed_ports.add(console_port)
            console_base = f"http://127.0.0.1:{console_port}"
            if os.environ.get("RUNTIME_BUILDER_MANAGED") == "1":
                os.environ["BUILDER_CONSOLE_CALLBACK_BASE_URL"] = console_base
            console_server = uvicorn.Server(uvicorn.Config(console_app, host="127.0.0.1", port=console_port, log_level="warning"))
            console_thread = threading.Thread(target=console_server.run, daemon=True)
            console_thread.start()
            wait_until(lambda: httpx.get(f"{console_base}/healthz", trust_env=False).status_code == 200)
            if args.node_control_demo:
                import asyncio

                async def admit_f7():
                    from console_api.db import SessionLocal

                    async with SessionLocal() as session:
                        await console_app.state.isolated_node_control.admit_fresh_nodes(session)

                asyncio.run(admit_f7())
            if not args.ticket_readonly_demo:
                owner_browser_fixture.seed(console_base)
            if section48_tools_info is not None:
                # Bind the catalog user identity to the Console operator and save the
                # fixed synthetic target as a real Console draft via the product API.
                import section48_tools_browser_fixture

                section48_tools_info.update(
                    section48_tools_browser_fixture.seed_console(console_base, section48_tools_info)
                )
            if args.console_closeout and not args.demo_no_migrations:
                # Fixture-only tables are deliberately separate from migrated production schema.
                # Never install this synthetic surface into any caller-provided database.
                from sqlalchemy import create_engine

                from runtime.api import isolated_datasets, isolated_evaluations  # register shared fixture metadata

                target = temporary / "runtime.db"
                if db.engine.url.get_backend_name() != "sqlite" or db.engine.url.database != str(target) or not target.is_file():
                    raise RuntimeError("Console closeout fixture requires migrated private temporary SQLite")
                fixture_engine = create_engine("sqlite:///" + str(target))
                try:
                    isolated_datasets.Base.metadata.create_all(fixture_engine)
                finally:
                    fixture_engine.dispose()
            if args.demo_no_migrations or args.console_closeout:
                import f11_dataset_fixture

                f11_dataset_fixture.seed(console_base)
                f11_dataset_fixture.install(app, auth.settings.jwt_issuer)
                import f11_evaluation_fixture

                f11_evaluation_fixture.install(app)
                with httpx.Client(base_url=base, headers={"Authorization": f"Bearer {admin}"}, trust_env=False) as seed:
                    assert (
                        seed.post(
                            "/admin/agents",
                            json={
                                "agent_id": "f11-dataset-demo",
                                "version": "1",
                                "harness": "mock",
                                "model_alias": "default-chat",
                                "config": {"tools": ["ticket.get"]},
                            },
                        ).status_code
                        == 201
                    )
                    assert seed.post("/admin/agents/f11-dataset-demo/versions/1/publish", json={"eval_passed": True}).status_code == 200
        if args.analytics_readonly_demo:
            with httpx.Client(base_url=base, headers={"Authorization": f"Bearer {admin}"}, trust_env=False) as seed:
                assert (
                    seed.post(
                        "/admin/agents",
                        json={
                            "agent_id": "f10-order-count",
                            "version": "1",
                            "harness": "mock",
                            "model_alias": "synthetic-analytics",
                            "config": {"tools": ["analytics.order_count"]},
                        },
                    ).status_code
                    == 201
                )
                assert seed.post("/admin/agents/f10-order-count/versions/1/publish", json={"eval_passed": True}).status_code == 200
                assert (
                    seed.post(
                        "/admin/agents",
                        json={
                            "agent_id": "f10-order-groups",
                            "version": "1",
                            "harness": "mock",
                            "model_alias": "synthetic-analytics",
                            "config": {"tools": ["analytics.order_groups"]},
                        },
                    ).status_code
                    == 201
                )
                assert seed.post("/admin/agents/f10-order-groups/versions/1/publish", json={"eval_passed": True}).status_code == 200
                if args.order_compare_demo:
                    assert (
                        seed.post(
                            "/admin/agents",
                            json={
                                "agent_id": "f10-order-compare",
                                "version": "1",
                                "harness": "mock",
                                "model_alias": "synthetic-analytics",
                                "config": {"tools": ["analytics.order_compare"]},
                            },
                        ).status_code
                        == 201
                    )
                    assert seed.post("/admin/agents/f10-order-compare/versions/1/publish", json={"eval_passed": True}).status_code == 200
                    assert (
                        seed.post(
                            "/admin/agents",
                            json={
                                "agent_id": "f10-order-amount-compare",
                                "version": "1",
                                "harness": "mock",
                                "model_alias": "synthetic-analytics",
                                "system_prompt": "合成已完成订单分币种双窗金额对比",
                                "config": {"tools": ["analytics.order_amount_compare"]},
                            },
                        ).status_code
                        == 201
                    )
                    assert (
                        seed.post("/admin/agents/f10-order-amount-compare/versions/1/publish", json={"eval_passed": True}).status_code
                        == 200
                    )

        if args.analytics_readonly_demo:
            # 固定合成场景仅在可销毁只读profile中预置；不使用生产发布通道。
            with httpx.Client(base_url=base, headers={"Authorization": f"Bearer {admin}"}, trust_env=False) as seed:
                for name, filename in (
                    ("experience-ticket", "ticket-readonly.json"),
                    ("experience-sales", "sales-readonly.json"),
                    ("experience-orders", "order-metrics.json"),
                ):
                    pack = json.loads((Path(__file__).resolve().parents[1] / "apps/console-web/src/scenarios" / filename).read_text())
                    assert seed.post("/admin/agents", json={"agent_id": name, "version": "1", **pack["agent"]}).status_code == 201
                    assert seed.post(f"/admin/agents/{name}/versions/1/publish", json={"eval_passed": True}).status_code == 200

        if args.ticket_readonly_demo:
            args.browser_info.write_text(json.dumps({"runtime": base, "console": console_base, "tokens": str(token_file),
                **({"builder_cancel_fault": cancel_fault_info} if cancel_fault_info else {})}))
            args.browser_info.chmod(0o600)
            print("PROFILE readonly-ticket mock-model mock-tool; no external effects", flush=True)
            threading.Event().wait(args.serve_seconds)
            return
        with httpx.Client(base_url=base, trust_env=False, timeout=10) as client:
            wait_until(lambda: client.get("/healthz").status_code == 200)
            admin_headers = {"Authorization": f"Bearer {admin}"}
            assert (
                client.post(
                    "/admin/agents",
                    headers=admin_headers,
                    json={
                        "agent_id": "s12-workbench",
                        "version": "1",
                        "harness": "mock",
                        "config": {"tools": ["echo", "ticket.close_batch"], "user_input": True},
                    },
                ).status_code
                == 201
            )
            assert (
                client.post("/admin/agents/s12-workbench/versions/1/publish", headers=admin_headers, json={"eval_passed": True}).status_code
                == 200
            )
            if args.demo_no_migrations:
                assert (
                    client.post(
                        "/admin/agents",
                        headers=admin_headers,
                        json={
                            "agent_id": "f4-data-query",
                            "version": "1",
                            "harness": "mock",
                            "model_alias": "f4-synthetic-only",
                            "config": {"tools": ["data.query"]},
                        },
                    ).status_code
                    == 201
                )
                assert (
                    client.post(
                        "/admin/agents/f4-data-query/versions/1/publish", headers=admin_headers, json={"eval_passed": True}
                    ).status_code
                    == 200
                )
            alice, bob = ({"Authorization": f"Bearer {tokens[name]}"} for name in ["alice", "bob"])

            def create(content):
                response = client.post(
                    "/v1/runs", headers=alice, json={"agent_id": "s12-workbench", "input": [{"role": "user", "content": content}]}
                )
                assert response.status_code == 202
                return response.json()["run_id"]

            def state(run_id, expected):
                return client.get(f"/v1/runs/{run_id}", headers=alice).json().get("state") == expected

            run_id = create('!tool request_user_input {"prompt":"合成回答？","schema":{"type":"string"}}')
            wait_until(lambda: state(run_id, "input-required"))
            events = client.get(f"/v1/runs/{run_id}/events", headers=alice).json()
            call = next(event["payload"]["call_id"] for event in events if event["type"] == "input.requested")
            body = {"kind": "answer", "call_id": call, "value": "synthetic answer"}
            assert client.post(f"/v1/runs/{run_id}/input", headers=bob, json=body).status_code == 403
            assert client.post(f"/v1/runs/{run_id}/input", headers=alice, json=body).status_code == 200
            wait_until(lambda: state(run_id, "completed"))
            run_id = create('!tool ticket.close_batch {"ids":["SYNTHETIC-ONLY"]}')
            wait_until(lambda: state(run_id, "auth-required"))
            events = client.get(f"/v1/runs/{run_id}/events", headers=bob).json()
            decision = next(event["payload"] for event in events if event["type"] == "tool.decision")
            body = {"call_id": decision["call_id"], "params_hash": decision["params_hash"]}
            assert client.post(f"/v1/runs/{run_id}/approve", headers=alice, json=body).status_code == 403
            assert client.post(f"/v1/runs/{run_id}/approve", headers=bob, json=body).status_code == 200
            wait_until(lambda: state(run_id, "completed"))
            assert writes == ["ticket.close_batch"]
            credential_runs = []
            for _scenario in range(2):
                credential_run = create("S12_E2E_CREDENTIAL_EXPIRY")
                wait_until(lambda run_id=credential_run: state(run_id, "input-required"))
                history = client.get(f"/v1/runs/{credential_run}/events", headers=alice).json()
                asked = next(event["payload"] for event in history if event["type"] == "input.requested")
                assert asked["kind"] == "answer"
                assert (
                    client.post(
                        f"/v1/runs/{credential_run}/input",
                        headers=alice,
                        json={"kind": "answer", "call_id": asked["call_id"], "value": "synthetic expiry preparation"},
                    ).status_code
                    == 200
                )

                def credential_pending(run_id=credential_run):
                    if not state(run_id, "input-required"):
                        return False
                    rows = client.get(f"/v1/runs/{run_id}/events", headers=alice).json()
                    requests = [row["payload"] for row in rows if row["type"] == "input.requested"]
                    return requests[-1].get("kind") == "credential"

                wait_until(credential_pending)
                credential_runs.append(credential_run)
            print(
                "PASS actual isolated Runtime: answer by initiator -> same Run completed; self approval 403; "
                "other signed test user approves -> one synthetic write; no external effects",
                flush=True,
            )
            print(
                f"PROFILE Runtime={base}; Agent=s12-workbench; test_token_file={token_file}; "
                "Mock Harness/policy/IdP, no production identity claim",
                flush=True,
            )
            if args.browser_info:
                from fastapi import FastAPI, Request
                from fastapi.responses import JSONResponse

                feedback_agent = "s12-feedback-audit"
                with httpx.Client(base_url=console_base, trust_env=False, timeout=10) as control:
                    assert (
                        control.post(
                            "/agents", json={"agent_id": feedback_agent, "version": "1", "harness": "mock", "config": {"tools": []}}
                        ).status_code
                        == 201
                    )
                    assert control.post(f"/agents/{feedback_agent}/versions/1/publish", json={"eval_passed": True}).status_code == 200
                created = client.post(
                    "/v1/runs",
                    headers=alice,
                    json={"agent_id": feedback_agent, "input": [{"role": "user", "content": "S12 feedback audit synthetic setup"}]},
                )
                assert created.status_code == 202
                feedback_run = created.json()["run_id"]
                wait_until(lambda: state(feedback_run, "completed"))
                day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
                feedback_info = {
                    "agent": feedback_agent,
                    "run_id": feedback_run,
                    "since": day.isoformat(),
                    "until": (day + timedelta(days=1)).isoformat(),
                }
                v2_agent = feedback_agent + "-v2"
                with httpx.Client(base_url=console_base, trust_env=False, timeout=10) as control:
                    assert (
                        control.post(
                            "/agents", json={"agent_id": v2_agent, "version": "1", "harness": "mock", "config": {"tools": []}}
                        ).status_code
                        == 201
                    )
                    assert control.post(f"/agents/{v2_agent}/versions/1/publish", json={"eval_passed": True}).status_code == 200
                created_v2 = client.post(
                    "/v1/runs",
                    headers=alice,
                    json={"agent_id": v2_agent, "input": [{"role": "user", "content": "isolated aggregation v2 fixture"}]},
                )
                assert created_v2.status_code == 202
                v2_run = created_v2.json()["run_id"]
                wait_until(lambda: state(v2_run, "completed"))
                feedback_info["v2"] = {"agent": v2_agent, "run_id": v2_run}
                fake_langfuse = FastAPI()
                trusted_scores = {}
                feedback_secret = uuid.uuid4().hex
                feedback_authorization = "Basic " + base64.b64encode(f"feedback-public:{feedback_secret}".encode()).decode()
                score = {
                    "id": "synthetic-feedback-score",
                    "name": "user_feedback",
                    "traceId": "synthetic-feedback-trace",
                    "value": 1,
                    "dataType": "NUMERIC",
                    "updatedAt": datetime.now(UTC).isoformat(),
                    "comment": "PRIVATE-FEEDBACK-COMMENT",
                    "metadata": {"run_id": feedback_run, "subject": "human:alice", "verified": True, "correction": "PRIVATE-CORRECTION"},
                }

                @fake_langfuse.middleware("http")
                async def feedback_read_only(request: Request, call_next):
                    feedback_methods.append(request.method)
                    if request.method != "GET":
                        return JSONResponse({"detail": "read-only fixture"}, status_code=405)
                    if request.url.path != "/healthz" and request.headers.get("authorization") != feedback_authorization:
                        return JSONResponse({"detail": "isolated source auth failed"}, status_code=401)
                    return await call_next(request)

                @fake_langfuse.get("/healthz")
                async def source_health():
                    return {"status": "ok"}

                @fake_langfuse.get("/api/public/v2/scores")
                async def source_scores(page: int = 1, limit: int = 100):
                    rows = [score, *list(trusted_scores.values())]
                    return {
                        "data": rows[(page - 1) * limit : page * limit],
                        "meta": {"page": page, "limit": limit, "totalItems": len(rows), "totalPages": (len(rows) + limit - 1) // limit},
                    }

                @fake_langfuse.get("/api/public/traces/synthetic-feedback-trace")
                async def source_trace():
                    return {
                        "id": "synthetic-feedback-trace",
                        "sessionId": feedback_run,
                        "metadata": {
                            "attributes": {
                                "ai.tenant_id": "default",
                                "ai.agent_id": feedback_agent,
                                "ai.run_id": feedback_run,
                                "ai.subject": "human:alice",
                            }
                        },
                    }

                @fake_langfuse.get("/api/public/traces/{trace_id}")
                async def trusted_read_trace(trace_id: str):
                    payload = next((row for row in list(trusted_scores.values()) if row["traceId"] == trace_id), None)
                    if payload is None:
                        return JSONResponse({"detail": "not found"}, status_code=404)
                    meta = payload["metadata"]
                    return {
                        "id": trace_id,
                        "sessionId": meta["run_id"],
                        "metadata": {"attributes": {"ai." + key: meta[key] for key in ("tenant_id", "agent_id", "run_id", "subject")}},
                    }

                feedback_port = port()
                allowed_ports.add(feedback_port)
                feedback_base = f"http://127.0.0.1:{feedback_port}"
                os.environ.update(LANGFUSE_HOST=feedback_base, LANGFUSE_PUBLIC_KEY="feedback-public", LANGFUSE_SECRET_KEY=feedback_secret)
                feedback_server = uvicorn.Server(uvicorn.Config(fake_langfuse, host="127.0.0.1", port=feedback_port, log_level="warning"))
                feedback_thread = threading.Thread(target=feedback_server.run, daemon=True)
                feedback_thread.start()
                wait_until(lambda: httpx.get(feedback_base + "/healthz", trust_env=False).status_code == 200)
                from observe_adapter import feedback_protocol
                from observe_adapter.main import app as observe_app
                from runtime.api import feedback_writes

                trusted_posts = []

                def trusted_source(request):
                    assert request.headers.get("authorization") == feedback_authorization
                    if request.method == "POST":
                        assert request.url.path == "/api/public/scores"
                        payload = json.loads(request.content)
                        assert payload["traceId"] != "0" * 32
                        assert all(
                            row["metadata"]["run_id"] == payload["metadata"]["run_id"]
                            for row in trusted_scores.values()
                            if row["traceId"] == payload["traceId"]
                        )
                        trusted_posts.append(payload["id"])
                        assert trusted_posts.count(payload["id"]) == 1
                        trusted_scores[payload["id"]] = payload
                        return httpx.Response(200, json={"id": payload["id"]})
                    assert request.method == "GET"
                    if request.url.path.startswith("/api/public/v2/scores/"):
                        payload = trusted_scores.get(request.url.path.rsplit("/", 1)[-1])
                        return httpx.Response(200, json=payload) if payload else httpx.Response(404)
                    if request.url.path.startswith("/api/public/traces/"):
                        trace_id = request.url.path.rsplit("/", 1)[-1]
                        payload = next((row for row in trusted_scores.values() if row["traceId"] == trace_id), None)
                        if payload:
                            meta = payload["metadata"]
                            return httpx.Response(
                                200,
                                json={
                                    "id": trace_id,
                                    "sessionId": meta["run_id"],
                                    "metadata": {
                                        "attributes": {"ai." + key: meta[key] for key in ("tenant_id", "subject", "run_id", "agent_id")}
                                    },
                                },
                            )
                    return httpx.Response(404)

                os.environ.update(
                    FEEDBACK_LOCAL_PROTOCOL="1",
                    FEEDBACK_LOCAL_EVIDENCE_READ="1",
                    OBSERVE_ENV="dev",
                    FEEDBACK_LOCAL_SERVICE_TOKEN=uuid.uuid4().hex + uuid.uuid4().hex,
                    FEEDBACK_LOCAL_OBSERVE_URL="http://127.0.0.1:1",
                )
                os.environ["EGRESS_ALLOWLIST"] = os.environ.get("EGRESS_ALLOWLIST", "") + ",http://127.0.0.1:1"
                feedback_protocol._transport = httpx.MockTransport(trusted_source)
                feedback_writes._transport = httpx.ASGITransport(app=observe_app)
                if args.r2_mainline:
                    # Only initialization fixtures were seeded under the legacy flag profile.
                    # All subsequent browser-created business Agents face the real formal gates.
                    from console_api import eval_gate

                    eval_gate.MODE = "formal"
                    os.environ["CONSOLE_EVAL_GATE"] = "formal"
                    os.environ["RUNTIME_QUALITY_GATE"] = "1"
                owner_descriptor_preflight = None
                semantic_provider_preflight = None
                if os.environ.get("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION") == "1":
                    from builder_semantic_owner_preflight import preflight as semantic_preflight
                    semantic_provider_preflight = semantic_preflight(base, tokens["alice"])
                if args.builder_conversation and os.environ.get("BUILDER_MANAGED_RUNTIME") == "1":
                    from builder_descriptor_owner_preflight import preflight
                    owner_descriptor_preflight = preflight(base, tokens["alice"])
                args.browser_info.write_text(
                    json.dumps(
                        {
                            **({"builder_descriptor_preflight": owner_descriptor_preflight} if owner_descriptor_preflight else {}),
                            **({"semantic_provider_preflight": semantic_provider_preflight} if semantic_provider_preflight else {}),
                            **({"section48_tools": section48_tools_info} if section48_tools_info else {}),
                            "mainline_profile": {
                                "enabled": args.r2_mainline,
                                "synthetic_rag": args.r2_rag,
                                "pretrained_rag": args.r2_rag_neural,
                                "generative_rag": args.r2_rag_generative,
                                "faithfulness_rag": args.r2_rag_faithfulness,
                                "isolated_quality": args.r2_isolated_quality,
                                "governed_draft": args.r2_governed_draft,
                                "governed_replay": args.r2_governed_replay,
                                "builder_conversation": args.builder_conversation,
                                "gate": "formal" if args.r2_mainline else "flag",
                                "synthetic_min_items": 1 if args.r2_mainline else None,
                            },
                            "runtime": base,
                            "console": console_base,
                            "tokens": str(token_file),
                            "jwt_leeway_s": auth.settings.jwt_leeway_s,
                            "credential_runs": credential_runs,
                            "feedback": feedback_info,
                            **({"builder_cancel_fault": cancel_fault_info} if cancel_fault_info else {}),
                        }
                    )
                )
                args.browser_info.chmod(0o600)
            if args.serve:
                threading.Event().wait(args.serve_seconds)
    except KeyboardInterrupt:
        print("STOP isolated workbench fixture requested", flush=True)
    finally:
        # A terminal interrupt can reach both parent and child; do not interrupt cleanup twice.
        import signal

        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if cancel_fault_gate is not None:
            cancel_fault_gate.disarm()
        if console_server is not None:
            console_server.should_exit = True
        if console_thread is not None:
            console_thread.join(timeout=10)
        if feedback_server is not None:
            feedback_server.should_exit = True
        if feedback_thread is not None:
            feedback_thread.join(timeout=10)
        server.should_exit = True
        thread.join(timeout=10)
        if console_server is not None:
            close_f7 = getattr(console_app.state, "close_f7_fixture", None)
            if close_f7 is not None:
                close_f7()
            alert_store = getattr(console_app.state, "isolated_alert_store", None)
            if alert_store is not None:
                alert_store.close()
                print("CLEANUP isolated alert SQLite removed", flush=True)
        (temporary / "f4-synthetic.sqlite").unlink(missing_ok=True)
        token_file.unlink(missing_ok=True)
        if args.browser_info:
            args.browser_info.unlink(missing_ok=True)
        if (
            thread.is_alive()
            or (console_thread is not None and console_thread.is_alive())
            or (feedback_thread is not None and feedback_thread.is_alive())
            or any(method != "GET" for method in feedback_methods)
        ):
            raise RuntimeError("temporary Runtime or Console did not stop")
        if args.ticket_readonly_demo:
            import shutil

            shutil.rmtree(temporary)
            print("CLEANUP readonly ticket temporary fixture removed", flush=True)


if __name__ == "__main__":
    main()
