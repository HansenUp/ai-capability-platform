"""Independent signed callback edge cases; HTTP-contract evidence only."""

import pytest
from test_builder_confirmation_bridge_v1 import SID, TID, body, client, headers  # noqa: F401
from test_builder_confirmation_observation_v1 import ledger  # noqa: F401

from ai_contract import builder_context_transport as transport


@pytest.mark.parametrize("mutation", ["expired", "future", "rotated_key", "session_path", "turn_path"])
async def test_old_or_rebound_proof_never_reaches_observation(client, monkeypatch, mutation):  # noqa: F811
    c, calls = client
    monkeypatch.setattr(transport.time, "time", lambda: 10000)
    data = body()
    signed_headers = headers(data)
    url = f"/builder/sessions/{SID}/confirmation-observation/{TID}"
    if mutation == "expired":
        monkeypatch.setattr(transport.time, "time", lambda: 10091)
    elif mutation == "future":
        monkeypatch.setattr(transport.time, "time", lambda: 9984)
    elif mutation == "rotated_key":
        monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "11" * 32)
    elif mutation == "session_path":
        url = url.replace(SID, "9" * 32)
    else:
        url = url.replace(TID, "8" * 32)
    result = await c.post(url, json=data, headers=signed_headers)
    assert result.status_code == 403
    assert calls == []


async def test_same_parent_and_child_is_shape_rejection_before_any_read(client):  # noqa: F811
    c, calls = client
    data = body()
    signed_headers = headers(data)
    data["child_run_id"] = data["parent_run_id"]
    result = await c.post(f"/builder/sessions/{SID}/confirmation-observation/{TID}", json=data, headers=signed_headers)
    assert result.status_code == 422
    assert calls == []


async def test_runtime_source_does_not_sign_stale_catalog_after_second_identity(monkeypatch):
    """Sequence counterexample only; identity/catalog/ledger are controlled stubs."""
    from contextlib import asynccontextmanager
    from copy import deepcopy
    from types import SimpleNamespace

    from fastapi import HTTPException, Response
    from starlette.requests import Request

    from ai_contract import builder_human_sources_v1 as sources
    from ai_contract import builder_semantic_extract_v5 as semantic
    from ai_contract.builder_managed_transport import HEADER, sign_packet
    from console_api import builder_human_source_reader_v1 as reader
    from console_api import builder_semantic_runtime_v5 as source
    from console_api import builder_semantic_service_v1 as service
    from console_api.auth import Operator, Role

    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "00" * 32)
    bundle = {"scope": {"agent_id": "target", "version": "1"}, "engineering_source": True}
    context = {"session_id": SID, "authorized_resources": ["synthetic-resource-v1"]}
    original = {
        "run_id": "run_" + "a" * 20,
        "binding": {
            "contract_digest": semantic.contract_digest(),
            "bundle": bundle,
            "baseline": None,
            "context": deepcopy(context),
            "operator_role": "ADMIN",
        },
    }
    turn = SimpleNamespace(
        state="planning",
        input={
            "semantic_extract_protocol": semantic.PROTOCOL,
            "semantic_extract_contract_digest": semantic.contract_digest(),
            source.REQUEST_KEY: original,
        },
    )

    class FakeSession:
        async def scalar(self, statement):
            return turn

    @asynccontextmanager
    async def factory():
        yield FakeSession()

    calls = 0

    async def identity(token, op):
        nonlocal calls
        calls += 1
        if calls == 2:
            context["authorized_resources"] = []

    async def current_context(*args):
        return deepcopy(context)

    async def owned_session(*args):
        return SimpleNamespace(agent_id="target", version="1")

    async def read_bundle(*args):
        return deepcopy(bundle)

    async def target_baseline(*args):
        return None

    monkeypatch.setattr(source, "_identity", identity)
    monkeypatch.setattr(source, "_token", lambda request: "synthetic-unit-token")
    monkeypatch.setattr(service, "current_context", current_context)
    monkeypatch.setattr(source.db, "SessionLocal", factory)
    monkeypatch.setattr(source.sessions, "owned_session", owned_session)
    monkeypatch.setattr(source.sessions, "target_baseline", target_baseline)
    monkeypatch.setattr(reader, "read_source_bundle", read_bundle)
    monkeypatch.setattr(reader, "recheck_source_bundle", read_bundle)
    packet = {
        "protocol": "builder-semantic-source-request-v1",
        "purpose": "semantic-current-source",
        "direction": "request",
        "session_id": SID,
        "turn_id": TID,
        "run_id": original["run_id"],
        "source_bundle_digest": sources.digest(bundle),
        "contract_digest": semantic.contract_digest(),
        "operator_role": "ADMIN",
    }
    proof = sign_packet(packet, tenant="test", subject="human:alice", session_id=SID)
    request = Request(
        {"type": "http", "method": "POST", "path": "/", "query_string": b"", "headers": [(HEADER.lower().encode(), proof.encode())]}
    )
    with pytest.raises(HTTPException) as exc:
        await source.runtime_source(SID, TID, source.SourceRequest(**packet), request, Response(), Operator("alice", "test", Role.ADMIN))
    assert exc.value.status_code == 409


def test_0018_cold_and_legacy_upgrade_preserve_nullable_protocol_pins(tmp_path):
    """Actual Alembic on two private SQLite files; no application business flow."""
    from datetime import UTC, datetime
    from pathlib import Path

    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config

    from ai_contract import builder_semantic_extract_v5 as v5
    from ai_contract import builder_semantic_extract_v6 as v6

    root = Path(__file__).resolve().parents[3]
    config = Config(str(root / "services/console-api/alembic.ini"))
    legacy_engine = sa.create_engine("sqlite:///" + str(tmp_path / "legacy.db"))
    with legacy_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0017_builder_capture_request")
        old_table = sa.Table("t_console_builder_session", sa.MetaData(), autoload_with=connection)
        old = {
            "id": "a" * 64,
            "tenant_id": "migration-synthetic",
            "user_id": "reviewer",
            "agent_id": "agent-" + "a" * 32,
            "version": "1",
            "revision": 1,
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
            "startup_request_id": "11111111-1111-4111-8111-111111111111",
            "startup_message": "  original full message\n  ",
            "startup_input_digest": "b" * 64,
        }
        connection.execute(old_table.insert().values(**old))
        connection.commit()
        before = dict(connection.execute(sa.select(old_table)).mappings().one())
        command.upgrade(config, "head")
        table = sa.Table("t_console_builder_session", sa.MetaData(), autoload_with=connection)
        columns = {c["name"]: c for c in sa.inspect(connection).get_columns(table.name)}
        for name in ("startup_planning_protocol", "startup_planning_contract_digest"):
            assert columns[name]["nullable"] is True and columns[name]["default"] is None
        after = dict(connection.execute(sa.select(table).where(table.c.id == old["id"])).mappings().one())
        assert all(after[k] == value for k, value in before.items())
        assert after["startup_planning_protocol"] is after["startup_planning_contract_digest"] is None
        for key, module in [("c", v5), ("d", v6)]:
            connection.execute(
                table.insert().values(
                    **{
                        **old,
                        "id": key * 64,
                        "startup_planning_protocol": module.PROTOCOL,
                        "startup_planning_contract_digest": module.contract_digest(),
                    }
                )
            )
        connection.commit()
        command.upgrade(config, "head")
        rows = list(connection.execute(sa.select(table)).mappings())
        assert len(rows) == 3
        assert rows[0]["startup_planning_protocol"] is None
        for row in rows[1:]:
            module = v5 if row["startup_planning_protocol"] == v5.PROTOCOL else v6
            assert row["startup_planning_contract_digest"] == module.contract_digest()
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version_console").scalar_one() == "0018_builder_startup_protocol"
    legacy_engine.dispose()

    cold_engine = sa.create_engine("sqlite:///" + str(tmp_path / "cold.db"))
    with cold_engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        columns = {c["name"]: c for c in sa.inspect(connection).get_columns("t_console_builder_session")}
        assert columns["startup_planning_protocol"]["nullable"] is True
        assert columns["startup_planning_contract_digest"]["nullable"] is True
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version_console").scalar_one() == "0018_builder_startup_protocol"
    cold_engine.dispose()


@pytest.mark.parametrize("pin", [None, "builder-semantic-extract-v5", "builder-semantic-extract-v6"])
async def test_direct_first_semantic_endpoint_uses_durable_pin_never_new_environment(ledger, monkeypatch, pin):  # noqa: F811
    """Actual SQLite startup source metadata; Runtime dispatch is a refusing stub."""
    from fastapi import HTTPException
    from sqlalchemy import delete, select

    from ai_contract import builder_human_sources_v1 as sources
    from console_api import builder_semantic_runtime_v5 as runtime
    from console_api import builder_semantic_service_v1 as service
    from console_api import builder_semantic_versions_v1 as versions
    from console_api import db
    from console_api.auth import Operator, Role
    from console_api.builder_contracts import payload_digest

    request_id = "33333333-3333-4333-8333-333333333333"
    message = "  unmodified original startup message\n  "
    op = Operator("alice", "test", Role.ADMIN)
    async with ledger.factory() as session:
        await session.execute(delete(db.BuilderConversationTurn))
        await session.execute(delete(db.BuilderActionRecord))
        owner = await session.get(db.BuilderSession, "s")
        owner.agent_id = "new-owned-startup-target"
        owner.revision = 1
        owner.startup_request_id = request_id
        owner.startup_message = message
        owner.startup_input_digest = payload_digest({"request_id": request_id, "message": message})
        owner.startup_planning_protocol = pin
        owner.startup_planning_contract_digest = versions.get(pin).contract_digest() if pin else None
        await session.commit()
    monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", versions.V6)
    monkeypatch.setattr(service.db, "SessionLocal", ledger.factory)
    monkeypatch.setattr(service, "_token", lambda request: "synthetic-source-only")

    async def identity(token, who):
        assert who == op

    async def context(*args):
        return {"session_id": "s", "agent_id": "new-owned-startup-target", "version": "1", "tenant_id": "test", "user_id": "alice"}

    packets = []

    async def refuse_runtime(packet, token, who):
        packets.append(packet)
        raise HTTPException(503, "engineering-no-dispatch")

    monkeypatch.setattr(service, "_identity", identity)
    monkeypatch.setattr(service, "current_context", context)
    monkeypatch.setattr(runtime, "extract", refuse_runtime)
    body = service.PlanInput(request_id="start-" + request_id, message=message, expected_revision=0)
    with pytest.raises(HTTPException) as exc:
        await service.plan("s", body, object(), op)
    assert exc.value.status_code == (409 if pin is None else 503)
    async with ledger.factory() as session:
        turns = list((await session.scalars(select(db.BuilderConversationTurn))).all())
        owner = await session.get(db.BuilderSession, "s")
        assert owner.startup_planning_protocol == pin
        if pin is None:
            assert turns == [] and packets == [] and owner.revision == 1
        else:
            assert len(turns) == len(packets) == 1
            turn = turns[0]
            selected = versions.get(pin)
            assert turn.input["message"] == message and turn.request_id == "start-" + request_id
            assert turn.input["semantic_extract_protocol"] == pin
            assert turn.input["semantic_extract_contract_digest"] == selected.contract_digest()
            assert turn.input["baseline"] is None
            assert turn.input["source_scope"]["agent_revision"] == 0
            assert turn.input["source_scope"]["session_revision"] == owner.revision == 2
            assert turn.input["source_scope"]["baseline_digest"] == sources.digest(None)
            assert turn.input_digest == payload_digest(body.model_dump())
            assert turn.state == "unknown" and turn.result["retry_automatically"] is False
            bound = packets[0]["binding"]
            assert bound.get("extract_protocol", versions.V5) == pin
            assert bound["contract_digest"] == selected.contract_digest()
