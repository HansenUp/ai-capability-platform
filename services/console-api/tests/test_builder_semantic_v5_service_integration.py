"""Actual SQLite intent/save CAS with controlled Runtime reply, no native model."""

import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
import test_builder_semantic_service_v1 as legacy

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v5 as v5
from ai_contract import builder_semantic_extract_v6 as v6
from ai_contract import builder_semantic_extract_v7 as v7
from ai_contract import builder_semantic_extract_v8 as v8
from ai_contract import builder_semantic_extract_v9 as v9
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from console_api import builder_semantic_runtime_v5 as bridge
from console_api import builder_semantic_service_v1 as service

setup = legacy.setup


def wire_for(packet):
    protocol = packet["binding"].get("extract_protocol", v5.PROTOCOL)
    if protocol == v9.PROTOCOL:
        old = deepcopy(packet)
        old["binding"]["extract_protocol"] = v8.PROTOCOL
        return {**wire_for(old), "protocol": v9.PROTOCOL}
    if protocol == v8.PROTOCOL:
        old = deepcopy(packet)
        old["binding"]["extract_protocol"] = v7.PROTOCOL
        wire = wire_for(old)
        refs = {x["resource_ref"] for x in wire["fields"] if x["resource_ref"] is not None}
        return {
            **{k: wire[k] for k in ("operation", "decision", "question", "clarification_reason")},
            "protocol": v8.PROTOCOL,
            "resource_ref": next(iter(refs)) if refs else None,
            "edits": {
                x["field"]: {
                    "m": x["mode"],
                    "q": x["source"]["quote"],
                    "p": x["source"]["pointer"],
                    "s": x["supersedes"],
                    "r": x["role_scope"],
                    "h": x["source"]["ref"],
                }
                for x in wire["fields"]
            },
        }

    b = packet["binding"]
    rows = sources.source_catalog(b["bundle"])["items"]
    row = rows[-1]
    text = row["message"]
    baseline = b["baseline"]
    if b.get("extract_protocol") == v7.PROTOCOL and "当前授权目录" in text:
        resource = v7.resource_catalog(b["bundle"], b["context"])
        items = []
        for field in v7.FIELDS:
            mode = "set" if field == "system_prompt" else "template_pending" if field == "config" else "select_resource"
            quote = "保持原文" if field == "system_prompt" else "采用兼容模板" if field == "config" else "从当前授权目录选择本地文本模型"
            items.append(
                {
                    "field": field,
                    "mode": mode,
                    "source": {"ref": row["source_ref"], "quote": quote, "pointer": None},
                    "supersedes": None,
                    "role_scope": "configuration_value",
                    "resource_ref": None if mode == "set" else resource["ref"],
                }
            )
        return {
            "protocol": v7.PROTOCOL,
            "operation": "create",
            "decision": "extract",
            "question": None,
            "clarification_reason": None,
            "fields": items,
        }
    refs = v5.baseline_refs(b["bundle"], baseline)
    content = {"system_prompt": "保持原文" if baseline is None else "更新后人设", "model_alias": "local-qwen", "harness": "mock"}
    config = '{"tools":[],"extensions":{"null":null,"items":[false,1]}}'
    fields = []
    for key in v5.FIELDS:
        keep = baseline is not None and key != "system_prompt"
        quote = "其余保持" if keep else config if key == "config" else content[key]
        start = text.index(quote)
        fields.append(
            {
                "field": key,
                "mode": "keep" if keep else "set",
                "source": {
                    "ref": row["source_ref"],
                    "start": start,
                    "end": start + len(quote),
                    "pointer": "" if key == "config" and not keep else None,
                },
                "supersedes": refs.get(key),
                "role_scope": "configuration_value",
            }
        )
    protocol = b.get("extract_protocol", v5.PROTOCOL)
    if protocol in {v6.PROTOCOL, v7.PROTOCOL}:
        for field in fields:
            location = field["source"]
            field["source"] = {"ref": location["ref"], "quote": text[location["start"] : location["end"]], "pointer": location["pointer"]}
    if protocol == v7.PROTOCOL:
        for field in fields:
            field["resource_ref"] = None
    return {
        "protocol": protocol,
        "operation": "create" if baseline is None else "update",
        "decision": "extract",
        "question": None,
        "clarification_reason": None,
        "fields": fields,
    }


@pytest.fixture(params=["v5", "v6", "v7", "v8", "v9"])
def integrated(setup, monkeypatch, request):
    c, h, sid, op, profile, calls, identity_calls = setup
    selected = {"v5": v5, "v6": v6, "v7": v7, "v8": v8, "v9": v9}[request.param]
    monkeypatch.setenv("CONSOLE_BUILDER_SEMANTIC_VERSION", selected.PROTOCOL)
    monkeypatch.setattr(bridge, "_identity", service._identity)
    observed = []

    async def extract(packet, token, current):
        assert current == op and token == h["X-AI-User-Token"]
        b = packet["binding"]
        source = {
            "protocol": "builder-semantic-source-request-v1",
            "purpose": "semantic-current-source",
            "direction": "request",
            "session_id": sid,
            "turn_id": b["turn_id"],
            "run_id": packet["run_id"],
            "operator_role": "ADMIN",
            "source_bundle_digest": sources.digest(b["bundle"]),
            "contract_digest": selected.contract_digest(),
        }
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url="http://test") as client:
            result = await client.post(
                f"/builder/semantic/sessions/{sid}/turns/{b['turn_id']}/runtime-source",
                json=source,
                headers={**h, HEADER: sign_packet(source, tenant=op.tenant, subject="human:" + op.user, session_id=sid)},
            )
        assert result.status_code == 200, result.text
        verify_packet(result.headers[HEADER], result.json(), tenant=op.tenant, subject="human:" + op.user, session_id=sid)
        observed.append(deepcopy(packet))
        wire = wire_for(packet)
        response_value = {
            "protocol": selected.PROTOCOL,
            "outcome": "completed",
            "creates_run": True,
            "authorizes_actions": False,
            "source_bundle_digest": sources.digest(b["bundle"]),
            "semantic_contract_digest": selected.contract_digest(),
            "extraction": wire,
            "binding": selected.bind_untrusted_extraction(
                b["bundle"], wire, baseline=b["baseline"], **({"context": b["context"]} if selected in {v7, v8, v9} else {})
            ),
            "raw_response": {
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": selected.native_function()["name"],
                                        "arguments": json.dumps(wire, ensure_ascii=False),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        }

        # Actual Runtime DB/HTTP serializes objects with sorted keys. Preserve
        # arrays and original raw arguments; v9 evidence must survive the hop.
        return json.loads(json.dumps(response_value, sort_keys=True)) if selected is v9 else response_value

    monkeypatch.setattr(bridge, "extract", extract)
    return c, h, op, sid, observed


def plan(env, message, revision):
    c, h, _, sid, observed = env
    result = c.post(
        f"/builder/semantic/sessions/{sid}/turns",
        headers=h,
        json={"request_id": uuid4().hex, "message": message, "expected_revision": revision},
    )
    assert result.status_code == 200, result.text
    return result.json()["turn"]


def save(env, turn):
    c, h, _, sid, _ = env
    preview = turn["semantic_preview"]
    result = c.post(
        f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/intent-confirm",
        headers=h,
        json={"request_id": uuid4().hex, **{k: preview[k] for k in ("preview_digest", "candidate_digest", "template_profile_digest")}},
    )
    assert result.status_code == 200, result.text
    action = result.json()["action"]
    saved = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h, json={"payload_digest": action["payload_digest"]})
    assert saved.status_code == 200, saved.text
    return saved.json(), action


def test_explicit_v5_source_callback_save_and_partial_update_preserve_baseline(integrated):
    env = integrated
    turn = plan(env, '人设保持原文，模型local-qwen，执行器mock，配置{"tools":[],"extensions":{"null":null,"items":[false,1]}}', 0)
    assert turn["input"][bridge.REQUEST_KEY]["run_id"] == env[-1][0]["run_id"]
    assert turn["input"][bridge.PARENT_KEY]["candidate_digest"] == turn["semantic_preview"]["candidate_digest"]
    saved, action = save(env, turn)
    c, h, _, sid, _ = env
    baseline = c.get(f"/builder/sessions/{sid}", headers=h).json()["baseline"]
    assert baseline["revision"] == 1 and baseline["config"]["extensions"]["null"] is None
    changed = plan(env, "人设改成更新后人设， 其余保持", 1)
    evidence = changed["semantic_preview"]["binding"]["revision_evidence"]
    assert {e["field"]: e["change_kind"] for e in evidence} == {
        "system_prompt": "replace",
        "model_alias": "keep",
        "harness": "keep",
        "config": "keep",
    }
    assert len(evidence) == 4
    save(env, changed)
    final = c.get(f"/builder/sessions/{sid}", headers=h).json()["baseline"]
    assert final["revision"] == 2 and final["system_prompt"] == "更新后人设" and final["config"] == baseline["config"]


def test_v7_resource_selection_is_explicit_template_then_real_human_save(integrated):
    env = integrated
    c, h, _, sid, observed = env
    import os

    from console_api import builder_semantic_versions_v1 as versions

    if os.environ["CONSOLE_BUILDER_SEMANTIC_VERSION"] not in {versions.V7, versions.V8, versions.V9}:
        pytest.skip("Resource selection is only the explicit v7 contract")
    turn = plan(env, "新人设为保持原文；从当前授权目录选择本地文本模型；采用兼容模板，并单独让我确认。", 0)
    preview = turn["semantic_preview"]
    assert preview["raw_candidate"]["config"] == {}
    assert preview["template_additions"] and preview["template_profile_digest"]
    assert preview["candidate"]["config"]["local_generation"]["policy"] == "locked-local-chat-v1"
    records = {r["field"]: r for r in preview["binding"]["revision_evidence"]}
    assert records["model_alias"]["value_origin"] == "current_catalog_selection"
    assert records["model_alias"]["original_quote"] != preview["candidate"]["model_alias"]
    assert records["config"]["value_origin"] == "pending_explicit_template_application"
    declined = c.post(
        f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/intent-confirm",
        headers=h,
        json={
            "request_id": uuid4().hex,
            "preview_digest": preview["preview_digest"],
            "candidate_digest": preview["candidate_digest"],
            "template_profile_digest": None,
        },
    )
    assert declined.status_code == 409
    assert c.get(f"/builder/sessions/{sid}", headers=h).json()["baseline"] is None
    save(env, turn)
    baseline = c.get(f"/builder/sessions/{sid}", headers=h).json()["baseline"]
    assert baseline["system_prompt"] == "保持原文" and baseline["revision"] == 1
    assert baseline["config"] == preview["candidate"]["config"] and len(observed) == 1
