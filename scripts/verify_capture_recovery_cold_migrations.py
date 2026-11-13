"""Pure local SQLite Alembic checks; no services, API, tokenizer or inference."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(p) for family in ["services", "packages", "harness-adapters", "mcp-servers"] for p in (ROOT / family).glob("*/src")]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def migrate(engine, service, revision):
    config = Config()
    config.set_main_option("script_location", str(ROOT / "services" / service / "migrations"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def exercise(directory, service, legacy):
    console = service == "console-api"
    old = "0016_builder_regression_request" if console else "0022"
    head = "0017_builder_capture_request" if console else "0023"
    table_name = "t_console_builder_session" if console else "t_quality_capture"
    additions = (
        ["last_capture_intent_request_id", "last_capture_intent_digest", "last_capture_intent_body", "last_capture_intent_resolved_id"]
        if console
        else ["request_metadata"]
    )
    engine = sa.create_engine("sqlite:///" + str(directory / (service + ("-legacy" if legacy else "-empty") + ".db")))
    before = None
    try:
        if legacy:
            migrate(engine, service, old)
            table = sa.Table(table_name, sa.MetaData(), autoload_with=engine)
            if console:
                values = {
                    "id": "c" * 64,
                    "tenant_id": "default",
                    "user_id": "alice",
                    "agent_id": "synthetic-cold-agent",
                    "version": "1",
                    "revision": 7,
                    "pending_action_id": None,
                    "created_at": datetime(2026, 11, 9),
                    "updated_at": datetime(2026, 11, 9),
                    "last_capture_request_id": "11111111-1111-4111-8111-111111111111",
                    "last_dataset_id": "22222222-2222-4222-8222-222222222222",
                    "last_regression_id": "33333333-3333-4333-8333-333333333333",
                }
            else:
                values = {
                    "capture_id": "44444444-4444-4444-8444-444444444444",
                    "tenant_id": "default",
                    "subject": "human:alice",
                    "agent_id": "synthetic-cold-agent",
                    "source_run_id": "run_cold_original",
                    "source_binding": {"typed": [None, False, 0, 0.25]},
                    "source_digest": "a" * 64,
                    "preview_digest": "b" * 64,
                    "redaction_policy_version": "public-text-pii-v1",
                    "fields": ["input", "output"],
                    "input": "public synthetic original input",
                    "expected_output": "public synthetic original answer",
                    "request_id": "55555555-5555-4555-8555-555555555555",
                    "request_digest": "d" * 64,
                    "created_at": datetime(2026, 11, 9),
                }
            with engine.begin() as connection:
                connection.execute(table.insert().values(**values))
            with engine.connect() as connection:
                before = dict(connection.execute(sa.select(table)).mappings().one())
        migrate(engine, service, head)
        columns = {c["name"]: c for c in sa.inspect(engine).get_columns(table_name)}
        assert all(name in columns and columns[name]["nullable"] for name in additions)
        table = sa.Table(table_name, sa.MetaData(), autoload_with=engine)
        with engine.connect() as connection:
            rows = [dict(row) for row in connection.execute(sa.select(table)).mappings()]
            version_query = "SELECT version_num FROM alembic_version_console" if console else "SELECT version_num FROM alembic_version"
            actual = connection.execute(sa.text(version_query)).scalar_one()
        assert actual == head
        if legacy:
            assert len(rows) == 1
            assert {key: rows[0][key] for key in before} == before
            assert all(rows[0][key] is None for key in additions)
        else:
            assert rows == []
        return {
            "service": service,
            "path": "legacy-to-head" if legacy else "empty-to-head",
            "revision": actual,
            "new_columns_nullable": True,
            "legacy_all_columns_exact": before is None or {key: rows[0][key] for key in before} == before,
            "legacy_new_columns_SQL_NULL": not legacy or all(rows[0][key] is None for key in additions),
            "legacy_row_digest": digest(before) if before else None,
            "row_count": len(rows),
        }
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Never overwrite previous migration evidence")
    with tempfile.TemporaryDirectory(prefix="capture-recovery-cold-") as temporary:
        results = [exercise(Path(temporary), service, legacy) for service in ["console-api", "runtime"] for legacy in [False, True]]
    result = {
        "protocol": "capture-recovery-cold-migrations-v1",
        "pass": True,
        "results": results,
        "temporary_databases_removed": True,
        "services_started": 0,
        "API_calls": 0,
        "model_calls": 0,
        "tokenizer_calls": 0,
        "scope": (
            "Fresh real SQLite Alembic chain plus synthetic old-row preservation only; no production data or authorization/quality claim."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"pass": True, "checks": len(results), "output": str(args.output)}))


if __name__ == "__main__":
    main()
