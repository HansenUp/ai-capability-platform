import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from local_validation_env import fixture_egress  # noqa: E402


def enabled():
    return {"RUNTIME_EXTERNAL_VALIDATION_ENABLED": "1", "RUNTIME_EXTERNAL_SEMANTIC_VALIDATION": "1",
            "EGRESS_ALLOWLIST": "http://synthetic.test:8085",
            **{f"RUNTIME_EXTERNAL_{kind}_BASE_URL": "http://synthetic.test:8085/deployment/v1"
               for kind in ("CHAT", "EMBEDDING", "RERANK")}}


def test_default_fixture_does_not_inherit_arbitrary_external_access():
    assert fixture_egress({"EGRESS_ALLOWLIST": "http://synthetic.test:8085"}) == "http://idp.test"
    env = enabled()
    del env["RUNTIME_EXTERNAL_SEMANTIC_VALIDATION"]
    assert fixture_egress(env) == "http://idp.test"


def test_explicit_opt_in_preserves_independent_exact_origin_for_prefixed_endpoints():
    assert fixture_egress(enabled()) == "http://idp.test,http://synthetic.test:8085"


def test_wrong_port_or_missing_grant_fails_before_any_model_request():
    env = enabled()
    env["EGRESS_ALLOWLIST"] = "http://synthetic.test:8086"
    with pytest.raises(ValueError, match="missing"):
        fixture_egress(env)
