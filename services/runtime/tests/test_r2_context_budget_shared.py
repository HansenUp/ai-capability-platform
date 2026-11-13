"""Console and Runtime share the same strict budget shape contract."""
import pytest
from ai_contract.context_budget import ContextConfigError, config_of

@pytest.mark.parametrize("value", [True, 0, -1, 1.5, "100", 2000001])
def test_reject_invalid_integer(value):
    with pytest.raises(ContextConfigError):
        config_of({"context_metering": {"limits": {"history": value}}})

@pytest.mark.parametrize("value", [1, 2000000])
def test_inclusive_boundaries(value):
    assert config_of({"context_metering": {"limits": {"history": value}}}).limits == {"history": value}

def test_copy_and_unknown_partition():
    limits = {"tools": 3}
    parsed = config_of({"context_metering": {"limits": limits}})
    parsed.limits["tools"] = 4
    assert limits == {"tools": 3}
    with pytest.raises(ContextConfigError):
        config_of({"context_metering": {"limits": {"other": 4}}})

def test_independent_limits_not_artificial_sum():
    parsed = config_of({"context_metering": {"max_input_tokens": 1, "limits": {"history": 100}}})
    assert parsed.max_input_tokens == 1
    assert parsed.limits["history"] == 100
