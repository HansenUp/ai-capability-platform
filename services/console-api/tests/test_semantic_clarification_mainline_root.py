"""Valid missing-persona clarification must reach the product without a save action.

Controlled provider reply, real Console SQLite/source callbacks; native model0.
The consumed MT01 response is unknown and is never reconstructed by this test.
"""
import pytest
import test_builder_semantic_v5_service_integration as upstream

setup = upstream.setup
integrated = upstream.integrated


@pytest.mark.parametrize('integrated', ['v9'], indirect=True)
def test_valid_missing_persona_round_preserves_original_and_allows_human_reply(integrated, monkeypatch):
    c, headers, _, sid, observed = integrated
    question = '请提供这个助手的完整人设。'
    wire = {
        'protocol': 'builder-semantic-extract-v9',
        'operation': 'create', 'decision': 'clarify', 'question': question,
        'clarification_reason': 'missing_field', 'resource_ref': None, 'edits': {},
    }
    monkeypatch.setattr(upstream, 'wire_for', lambda packet: wire)
    original = 'Public software clarification probe: persona has not been supplied.'
    turn = upstream.plan(integrated, original, 0)
    assert turn['input']['message'] == original
    assert turn['state'] == 'completed'
    preview = turn['semantic_preview']
    assert preview['extraction'] == wire
    assert preview['candidate'] is None and preview['human_intent_confirmed'] is False
    assert preview['next_step'] == 'clarify' and preview['saveable'] is False
    assert turn['result']['decision'] == 'clarify' and turn['result']['question'] == question
    assert len(observed) == 1
    current = c.get('/builder/sessions/' + sid, headers=headers)
    assert current.status_code == 200
    body = current.json()
    assert body['baseline'] is None and body['session']['pending_action_id'] is None and body['actions'] == []
