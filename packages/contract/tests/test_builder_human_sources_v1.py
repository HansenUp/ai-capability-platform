from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as source


def case():
    scope = dict(
        tenant_id="synthetic",
        user_id="alice",
        session_id="owned-session",
        agent_id="target",
        version="1",
        session_revision=2,
        agent_revision=0,
        baseline_digest=source.digest(None),
    )
    turns = [
        dict(
            turn_id="human-one",
            request_id="request-one",
            tenant_id="synthetic",
            user_id="alice",
            session_id="owned-session",
            session_revision=1,
            state="completed",
            message="原人类文本",
            agent_id="target",
            version="1",
            turn_input_digest="a" * 64,
            assistant_result={"decision": "clarify", "question": "哪种模式？"},
        ),
        dict(
            turn_id="human-two",
            request_id="request-two",
            tenant_id="synthetic",
            user_id="alice",
            session_id="owned-session",
            session_revision=2,
            state="planning",
            message="原人类回复",
            agent_id="target",
            version="1",
            turn_input_digest="b" * 64,
            assistant_result=None,
        ),
    ]
    return scope, turns


def build(scope, turns):
    return source.build_bundle(scope, turns, current_turn_id=turns[-1]["turn_id"], pending_action_id=None)


def test_complete_original_human_and_assistant_history_preserved_but_human_only_selectable():
    scope, turns = case()
    bundle = build(scope, turns)
    assert source.canonical(bundle["turns"]) == source.canonical(turns)
    assert bundle["eligible_human_turn_ids"] == ["human-one", "human-two"]
    catalog = source.source_catalog(bundle)
    assert [x["message"] for x in catalog["items"]] == ["原人类文本", "原人类回复"]
    assert all("哪种模式" not in x["message"] for x in catalog["items"])
    assert source.verify_bundle(bundle, scope, turns, current_turn_id="human-two", pending_action_id=None) == bundle


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "foreign"),
        ("user_id", "bob"),
        ("session_id", "other"),
        ("agent_id", "other-target"),
        ("version", "other-version"),
        ("session_revision", True),
        ("session_revision", 2),
    ],
)
def test_foreign_or_rewritten_historical_revision_rejected(field, value):
    scope, turns = case()
    turns[0][field] = value
    with pytest.raises(source.SourceError):
        build(scope, turns)


@pytest.mark.parametrize(
    "change", ["human_text", "assistant_text", "input_digest", "current_revision", "agent_revision", "baseline", "drop_history"]
)
def test_stale_bundle_rejected_against_complete_fresh_authoritative_source(change):
    scope, turns = case()
    bundle = build(scope, turns)
    if change == "human_text":
        turns[0]["message"] += " changed"
    elif change == "assistant_text":
        turns[0]["assistant_result"]["question"] += " changed"
    elif change == "input_digest":
        turns[0]["turn_input_digest"] = "c" * 64
    elif change == "current_revision":
        scope["session_revision"] = turns[-1]["session_revision"] = 3
    elif change == "agent_revision":
        scope["agent_revision"] += 1
    elif change == "baseline":
        scope["baseline_digest"] = source.digest({"tools": []})
    else:
        turns.pop(0)
    with pytest.raises(source.SourceError):
        source.verify_bundle(bundle, scope, turns, current_turn_id="human-two", pending_action_id=None)


@pytest.mark.parametrize("state", ["planning", "unknown"])
def test_prior_unresolved_run_blocks_new_source(state):
    scope, turns = case()
    turns[0]["state"] = state
    with pytest.raises(source.SourceError):
        build(scope, turns)


@pytest.mark.parametrize(
    "state,decision", [("cancelled", "propose"), ("failed", "unavailable"), ("completed", "propose"), ("completed", "refuse")]
)
def test_closed_nonclarification_history_kept_without_reviving_old_edit(state, decision):
    scope, turns = case()
    turns[0].update(state=state, assistant_result={"decision": decision, "question": "not user authority"})
    bundle = build(scope, turns)
    assert len(bundle["turns"]) == 2 and bundle["eligible_human_turn_ids"] == ["human-two"]


def test_pending_proposal_and_typed_scope_rejected():
    scope, turns = case()
    with pytest.raises(source.SourceError):
        source.build_bundle(scope, turns, current_turn_id="human-two", pending_action_id="original-action")
    scope["agent_revision"] = False
    with pytest.raises(source.SourceError):
        build(scope, turns)


def test_forged_eligibility_is_not_authorized_by_rehashing_bundle():
    scope, turns = case()
    turns[0]["state"] = "cancelled"
    bundle = build(scope, turns)
    forged = deepcopy(bundle)
    forged["eligible_human_turn_ids"].insert(0, "human-one")
    forged["bundle_digest"] = source.digest({k: v for k, v in forged.items() if k != "bundle_digest"})
    with pytest.raises(source.SourceError):
        source.source_catalog(forged)


def test_more_than_legacy_four_turns_preserved_without_truncation():
    scope, sample = case()
    turns = []
    for index in range(12):
        row = deepcopy(sample[0])
        row.update(turn_id=f"human-{index}", request_id=f"request-{index}", session_revision=index + 1)
        turns.append(row)
    turns[-1].update(state="planning", assistant_result=None)
    scope["session_revision"] = 12
    bundle = build(scope, turns)
    assert len(bundle["turns"]) == len(source.source_catalog(bundle)["items"]) == 12


def test_complete_history_bound_fails_instead_of_dropping_rows():
    scope, sample = case()
    turns = []
    for index in range(65):
        row = deepcopy(sample[0])
        row.update(turn_id=str(index), request_id=str(index), session_revision=index + 1)
        turns.append(row)
    turns[-1].update(state="planning", assistant_result=None)
    scope["session_revision"] = 65
    with pytest.raises(source.SourceError):
        build(scope, turns)
