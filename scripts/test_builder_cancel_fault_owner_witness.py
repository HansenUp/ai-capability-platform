import json
import sqlite3
import time
import uuid

import builder_cancel_fault_owner_witness as m
import httpx
import pytest
from builder_cancel_fault_fixture import FaultGate, create_owner_directory, signed_command


def witness():
    return dict(
        tenant_id="default",
        user_id="alice",
        session_id="s" * 64,
        turn_id="t" * 32,
        run_id="run_" + "r" * 32,
        definition_digest="d" * 64,
        operator_role="ADMIN",
        agent_version=m.PROFILE,
        planning_policy=m.POLICY,
        planner_manifest_digest=m.MANIFEST,
        planner_resource_contract_digest=m.RESOURCE,
        single_active_run_verified=True,
    )


def ready(w=None):
    w = w or witness()
    return {
        **w,
        "case_id": m.CASE,
        "fixture_sha256": "f" * 64,
        "request_id": "u" * 36,
        "startup_request_id": "u" * 36,
        "turn_request_id": "start-" + "u" * 36,
        "agent_id": "agent-a",
        "version": "1",
        "phase": "first_cancel_dialog_ready",
        "browser_holds_owner_secret": False,
    }


def test_no_cli_or_multiple_cli_never_proves_witness():
    assert m.verify_cli([dict(pid=1, comm="node")]) is None
    assert m.verify_cli([dict(pid=1, comm="model.request")]) is None
    assert m.verify_cli([dict(pid=2, comm="/actual/llama-completion")])["pid"] == 2
    with pytest.raises(m.Rejected, match="MULTIPLE"):
        m.verify_cli([dict(pid=2, comm="llama-completion"), dict(pid=3, comm="llama-completion")])


@pytest.mark.parametrize(
    "field,value", [("user_id", "bob"), ("tenant_id", "foreign"), ("phase", "not_ready"), ("browser_holds_owner_secret", True)]
)
def test_ready_scope_rejected(field, value):
    v = ready()
    v[field] = value
    with pytest.raises(m.Rejected):
        m.validate_ready(v, "f" * 64)


def database(root, r):
    cfg = {
        "managed_builder": {
            "decision_policy": m.POLICY,
            "planner_manifest_digest": m.MANIFEST,
            "planner_resource_contract_digest": m.RESOURCE,
        }
    }
    agent = dict(
        agent_id="platform-builder-" + m.hashlib.sha256(b"default").hexdigest()[:32],
        tenant_id="default",
        version=m.PROFILE,
        harness="managed-builder",
        model_alias="managed-builder-planner",
        system_prompt="not exported",
        config=cfg,
    )
    r["definition_digest"] = m.digest(agent)
    plan = {"message": "private fixture", "baseline": None}
    b = {
        "run_id": r["run_id"],
        "definition_digest": r["definition_digest"],
        "agent_version": m.PROFILE,
        "planning_policy": m.POLICY,
        "planner_manifest_digest": m.MANIFEST,
        "planner_resource_contract_digest": m.RESOURCE,
        "session_revision": 1,
        "planner_input_digest": m.digest(plan),
    }
    c = sqlite3.connect(root / "console.db")
    c.executescript("""CREATE TABLE t_console_builder_session(
id,tenant_id,user_id,agent_id,version,startup_request_id,pending_action_id,revision);
CREATE TABLE t_console_builder_conversation_turn(id,session_id,tenant_id,user_id,request_id,state,input,input_digest);""")
    c.execute(
        "INSERT INTO t_console_builder_session VALUES(?,?,?,?,?,?,?,?)",
        (r["session_id"], "default", "alice", r["agent_id"], "1", r["request_id"], None, 1),
    )
    c.execute(
        "INSERT INTO t_console_builder_conversation_turn VALUES(?,?,?,?,?,?,?,?)",
        (
            r["turn_id"],
            r["session_id"],
            "default",
            "alice",
            r["turn_request_id"],
            "planning",
            json.dumps(dict(managed_run=b, planner_input=plan)),
            "i" * 64,
        ),
    )
    c.commit()
    c.close()
    c = sqlite3.connect(root / "runtime.db")
    c.executescript("""CREATE TABLE t_run(run_id,tenant_id,subject,agent_id,agent_version,model_alias,session_id,state);
CREATE TABLE t_run_input(run_id,messages);
CREATE TABLE t_agent_version(agent_id,tenant_id,version,harness,model_alias,system_prompt,config);""")
    c.execute(
        "INSERT INTO t_run VALUES(?,?,?,?,?,?,?,?)",
        (
            r["run_id"],
            "default",
            "human:alice",
            agent["agent_id"],
            m.PROFILE,
            "managed-builder-planner",
            "builder-" + m.hashlib.sha256(r["session_id"].encode()).hexdigest()[:32],
            "working",
        ),
    )
    packet = dict(
        protocol="managed-builder-input-v1",
        session_id=r["session_id"],
        turn_id=r["turn_id"],
        operator_role="ADMIN",
        definition_digest=r["definition_digest"],
        plan_input=plan,
    )
    c.execute("INSERT INTO t_run_input VALUES(?,?)", (r["run_id"], json.dumps([dict(role="user", content=json.dumps(packet))])))
    c.execute(
        "INSERT INTO t_agent_version VALUES(?,?,?,?,?,?,?)",
        (*[agent[k] for k in ["agent_id", "tenant_id", "version", "harness", "model_alias", "system_prompt"]], json.dumps(cfg)),
    )
    c.commit()
    c.close()


def test_real_sqlite_exact_binding_and_no_mutation(tmp_path):
    r = ready()
    database(tmp_path, r)
    before = {p.name: p.read_bytes() for p in tmp_path.glob("*.db")}
    value = m.snapshot(tmp_path, r)
    assert value["operator_role"] == "ADMIN" and value["single_active_run_verified"] is True
    assert "private fixture" not in json.dumps(value) and "not exported" not in json.dumps(value)
    assert before == {p.name: p.read_bytes() for p in tmp_path.glob("*.db")}
    r["run_id"] = "other"
    with pytest.raises(m.Rejected):
        m.snapshot(tmp_path, r)


@pytest.mark.parametrize("change", ["cancel", "identity", "resource", "extra_run", "definition"])
def test_source_change_fails_closed(tmp_path, change):
    r = ready()
    database(tmp_path, r)
    if change in {"cancel", "identity"}:
        c = sqlite3.connect(tmp_path / "console.db")
        sql = (
            "UPDATE t_console_builder_conversation_turn SET state='cancelled'"
            if change == "cancel"
            else "UPDATE t_console_builder_session SET user_id='bob'"
        )
    else:
        c = sqlite3.connect(tmp_path / "runtime.db")
        sql = {
            "resource": "UPDATE t_agent_version SET config='{}'",
            "extra_run": "INSERT INTO t_run(run_id,state) VALUES('another','working')",
            "definition": "UPDATE t_agent_version SET system_prompt='changed'",
        }[change]
    c.execute(sql)
    c.commit()
    c.close()
    with pytest.raises((m.Rejected, KeyError)):
        m.snapshot(tmp_path, r)


class LocalRPC:
    def __init__(self, path, gate, consume):
        self.path = path
        self.gate = gate
        self.consume = consume
        self.actions = []

    def command(self, action, binding=None):
        self.actions.append(action)
        nonce = uuid.uuid4().hex
        signed_command(self.path, dict(action=action, nonce=nonce, issued_at=time.time(), binding=binding), self.path / (nonce + ".json"))
        if action == "read" and self.consume:
            self.consume()
            self.consume = None
        return self.gate.command(self.path / (nonce + ".json"))


def test_actual_gate_exact_packet_nondelivery_is_required(tmp_path):
    private = tmp_path / "owner"
    create_owner_directory(private)
    gate = FaultGate(private, fixture_opt_in=True)
    w = witness()
    r = ready(w)
    url = "http://127.0.0.1:1234/v1/builder/managed-runs/cancel"
    packet = m.packet_for(w)
    assert set(packet) == {"protocol", "run_id", "session_id", "turn_id", "operator_role"}
    assert packet["operator_role"] == "ADMIN"
    rpc = LocalRPC(private, gate, lambda: gate.consume(httpx.Request("POST", url), packet))
    path = tmp_path / "safe.json"
    m.arm_and_observe({"runtime": "http://127.0.0.1:1234"}, "f" * 64, r, w, time.time(), rpc, path)
    out = json.loads(path.read_bytes())
    assert out["phase"] == "dropped" and out["original_cancel_delivered"] is False
    assert rpc.actions == ["arm", "read"] and (path.stat().st_mode & 0o777) == 0o600
    assert (private / "secret").read_bytes().hex() not in path.read_text()


def test_expired_witness_never_arms(tmp_path):
    class RPC:
        def command(self, *args):
            raise AssertionError("must not arm")

    with pytest.raises(m.Rejected, match="EXPIRED"):
        m.arm_and_observe({"runtime": "http://127.0.0.1:1"}, "f" * 64, ready(), witness(), time.time() - 6, RPC(), tmp_path / "safe")


def test_no_drop_expires_not_fake_success(tmp_path):
    clock = [100.0]

    class RPC:
        def command(self, action, binding=None):
            return {"phase": "armed", "events": []}

    def sleep(_):
        clock[0] += 1

    with pytest.raises(m.Rejected, match="EXPIRED"):
        m.arm_and_observe(
            {"runtime": "http://127.0.0.1:1"},
            "f" * 64,
            ready(),
            witness(),
            100,
            RPC(),
            tmp_path / "safe",
            now=lambda: clock[0],
            sleep=sleep,
        )
    assert json.loads((tmp_path / "safe").read_bytes())["phase"] == "expired"


def test_probe_timestamp_starts_before_scan_and_does_not_refresh():
    clock = [100.0]

    def processes(_):
        clock[0] += 6
        return [{"pid": 2, "comm": "llama-completion"}]

    with pytest.raises(m.Rejected, match="EXPIRED"):
        m.fresh_witness(None, None, 1, read_snapshot=lambda *_: witness(), read_processes=processes, now=lambda: clock[0])


def test_late_scope_change_never_arms():
    snapshots = iter([witness(), {**witness(), "session_revision": 2}])
    with pytest.raises(m.Rejected, match="SOURCE_MOVED"):
        m.fresh_witness(
            None, None, 1, read_snapshot=lambda *_: next(snapshots), read_processes=lambda _: [{"pid": 2, "comm": "llama-completion"}]
        )


@pytest.mark.parametrize("case", m.EXPECTED_CASES)
def test_explicit_case_setup_and_ready_exact_pair(tmp_path, case):
    directory = tmp_path / "owner"
    create_owner_directory(directory)
    metadata = {
        "tokens": str(tmp_path / "tokens.json"),
        "owner_pid": 123,
        "runtime": "http://127.0.0.1:1234",
        "console": "http://127.0.0.1:1235",
        "builder_cancel_fault": {
            "enabled": True,
            "owner_directory": str(directory),
            "owner_path": "/__fixture/managed-builder/cancel-fault-owner",
            "owner_header": "X-Builder-Fixture-Owner",
        },
    }
    mp = tmp_path / "metadata.json"
    mp.write_bytes(m.canonical(metadata))
    gp = tmp_path / "grant.json"
    gp.write_bytes(
        m.canonical({"case_id": case, "fixture_sha256": m.sha_file(mp), "input_sha256": "a" * 64, "original_start_authorized": True})
    )
    m.validate_setup(mp, gp, m.sha_file(gp), expected_case=case)
    other = m.EXPECTED_CASES[1] if case == m.CASE else m.CASE
    with pytest.raises(m.Rejected):
        m.validate_setup(mp, gp, m.sha_file(gp), expected_case=other)
    r = {**ready(), "case_id": case}
    m.validate_ready(r, "f" * 64, expected_case=case)
    with pytest.raises(m.Rejected):
        m.validate_ready(r, "f" * 64, expected_case=other)


def test_cancel03_safe_gate_retains_explicit_case_and_raw_packet(tmp_path):
    private = tmp_path / "owner"
    create_owner_directory(private)
    gate = FaultGate(private, fixture_opt_in=True)
    w = witness()
    r = {**ready(w), "case_id": "P1-CANCEL03"}
    url = "http://127.0.0.1:1234/v1/builder/managed-runs/cancel"
    rpc = LocalRPC(private, gate, lambda: gate.consume(httpx.Request("POST", url), m.packet_for(w)))
    path = tmp_path / "safe.json"
    m.arm_and_observe({"runtime": "http://127.0.0.1:1234"}, "f" * 64, r, w, time.time(), rpc, path, expected_case="P1-CANCEL03")
    value = json.loads(path.read_bytes())
    assert value["case_id"] == "P1-CANCEL03" and value["phase"] == "dropped"
    assert value["cancel_packet_sha256"] == m.digest(m.packet_for(w))
    assert rpc.actions == ["arm", "read"]


def test_unbounded_case_and_default02_cross_case_rejected_before_arm(tmp_path):
    class RPC:
        def command(self, *_):
            raise AssertionError("Cross-case must not arm")

    for expected in [m.CASE, "P1-CANCEL99"]:
        with pytest.raises(m.Rejected):
            m.arm_and_observe(
                {"runtime": "http://127.0.0.1:1234"},
                "f" * 64,
                {**ready(), "case_id": "P1-CANCEL03"},
                witness(),
                time.time(),
                RPC(),
                tmp_path / "safe",
                expected_case=expected,
            )
    with pytest.raises(m.Rejected):
        m.validate_ready(ready(), "f" * 64, expected_case="P1-CANCEL99")
