import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from builder_semantic_owner_preflight import preflight  # noqa: E402

from ai_contract import builder_semantic_extract_v4 as semantic


def valid():
    return {"protocol": "builder-semantic-provider-v1", "semantic_protocol": semantic.PROTOCOL,
            "semantic_contract_digest": semantic.contract_digest(), "requested_model": "synthetic",
            "expected_response_model": "synthetic", "egress_allowed": True, "max_output_tokens": 512,
            "provider_request_sent": False, "read_only": True}


def test_effective_read_only_preflight_never_discloses_extra_response_fields():
    body = {**valid(), "unexpected_private_field": "synthetic-sensitive"}
    calls = []

    def handle(req):
        calls.append(req)
        assert req.method == "GET" and req.url.path == "/v1/builder/semantic-provider"
        return httpx.Response(200, json=body)

    result = preflight("http://127.0.0.1:1234", "synthetic", transport=httpx.MockTransport(handle))
    assert result == valid() and len(calls) == 1


@pytest.mark.parametrize("change", [{"egress_allowed": False}, {"max_output_tokens": 1024},
                                    {"provider_request_sent": True}, {"semantic_contract_digest": "0" * 64}])
def test_http200_is_not_enough_for_admission(change):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={**valid(), **change}))
    with pytest.raises(ValueError, match="failed"):
        preflight("http://127.0.0.1:1234", "synthetic", transport=transport)
