"""Versioned native limits retain legacy six and cap V6 at eight calls."""
import pytest

from runtime.execution import builder_managed_loop as contract
from runtime.execution import builder_managed_profiles as profiles


@pytest.mark.parametrize('limit', [6, 8])
def test_exact_limit_allows_last_and_refuses_next_dispatch(limit):
    budget = contract.Budget(native_limit=limit)
    for _ in range(limit):
        budget.start_native()
    assert budget.native_calls == limit
    with pytest.raises(contract.LoopLimit):
        budget.start_native()


@pytest.mark.parametrize('limit', [True, False, 6.0, '8', 0, 7, 9, None])
def test_native_limit_cannot_be_coerced_or_arbitrarily_extended(limit):
    with pytest.raises(contract.LoopLimit):
        contract.Budget(native_limit=limit)


@pytest.mark.parametrize('version', ['managed-builder-v1', 'managed-builder-v2', 'managed-builder-v3',
                                     'managed-builder-v4', 'managed-builder-v5'])
def test_old_profiles_always_keep_six(version):
    assert profiles.native_call_limit(version) == contract.MAX_NATIVE_CALLS == 6
    assert contract.Budget().native_limit == 6


def test_mutating_internal_limit_outside_allowlist_fails_closed():
    budget = contract.Budget()
    budget.native_limit = 100
    with pytest.raises(contract.LoopLimit):
        budget.start_native()


def test_versioned_raw_validator_counts_without_lowering_selection():
    raw = {'name': 'propose_intent', 'arguments': {'intent': {'execution': {'selection': 'chat.default'}}}}
    seen = []
    def validator(value):
        seen.append(value)
        return value
    budget = contract.Budget(native_limit=8)
    assert budget.start_tool(raw, validator=validator) == raw
    assert seen == [raw] and budget.steps == 1
    assert raw['arguments']['intent']['execution'] == {'selection': 'chat.default'}
