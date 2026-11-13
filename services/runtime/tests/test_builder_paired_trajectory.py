"""Actual ToolBroker trajectory binding, not reconstructed request arguments."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from runtime.execution import builder_managed_bridge as bridge
from runtime.execution import builder_managed_loop as contract

BINDING = dict(run_id="run_paired", session_id="a" * 64, turn_id="b" * 32,
               tenant_id="synthetic", subject="human:paired", definition_digest="c" * 64)


def rows():
    call_id = "d" * 32
    result = {"draft": None, "literal": {"string": "0.25", "float": 0.25, "bool": True, "null": None}}
    output = dict(protocol="managed-builder-tool-observation-v1", **BINDING,
                  tool_name="read_current_draft", result=result,
                  result_digest=bridge.hashlib.sha256(bridge.definition.canonical(result)).hexdigest())
    return [SimpleNamespace(seq=1, type="run.created", payload={}),
            SimpleNamespace(seq=3, type="tool.requested", payload={"call_id": call_id, "tool": "read_current_draft", "input": {}}),
            SimpleNamespace(seq=7, type="tool.result", payload={"call_id": call_id, "status": "ok", "output": output})]


def test_exact_actual_arguments_result_ids_and_sequences():
    source = rows()
    context = bridge.paired_context(source, BINDING, contract.check_call)
    step = context["trajectory"][0]
    assert step == dict(call_id="d" * 32, tool_name="read_current_draft", arguments={},
                        result=source[2].payload["output"]["result"], request_seq=3, result_seq=7)
    assert context["observations"] == [{"tool_name": "read_current_draft", "result": step["result"]}]
    # Canonical copies preserve types and cannot mutate source event args.
    step["arguments"]["unexpected"] = True
    assert source[1].payload["input"] == {}


@pytest.mark.parametrize("change", ["missing_args", "wrong_call", "duplicate_request", "duplicate_result",
    "pending", "reverse", "nonint", "failed", "owner", "hash", "wrong_tool", "overlap", "uuid_format"])
def test_invalid_or_unpaired_source_is_rejected(change):
    source = rows()
    if change == "missing_args":
        del source[1].payload["input"]
    elif change == "wrong_call":
        source[2].payload["call_id"] = "e" * 32
    elif change == "duplicate_request":
        source.insert(2, SimpleNamespace(seq=4, type="tool.requested", payload=deepcopy(source[1].payload)))
    elif change == "duplicate_result":
        source.append(SimpleNamespace(seq=8, type="tool.result", payload=deepcopy(source[2].payload)))
    elif change == "pending":
        source.pop()
    elif change == "reverse":
        source[2].seq = 2
    elif change == "nonint":
        source[1].seq = True
    elif change == "failed":
        source[2].payload["status"] = "error"
    elif change == "owner":
        source[2].payload["output"]["subject"] = "human:other"
    elif change == "hash":
        source[2].payload["output"]["result"]["draft"] = "changed"
    elif change == "wrong_tool":
        source[2].payload["output"]["tool_name"] = "discover_rag"
    elif change == "overlap":
        source.insert(2, SimpleNamespace(seq=4, type="tool.requested",
                      payload={"call_id": "e" * 32, "tool": "read_current_draft", "input": {}}))
    else:
        source[1].payload["call_id"] = "not-an-id"
    with pytest.raises(bridge.ManagedBridgeError):
        bridge.paired_context(source, BINDING, contract.check_call)
