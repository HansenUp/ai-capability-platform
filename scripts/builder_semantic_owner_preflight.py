"""Owned loopback config check before any synthetic semantic request."""
from urllib.parse import urlsplit

import httpx

from ai_contract import builder_semantic_extract_v4 as semantic


def preflight(base, token, *, transport=None):
    parsed = urlsplit(base)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.username
            or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}):
        raise ValueError("Owned loopback semantic preflight required")
    with httpx.Client(transport=transport, timeout=15, trust_env=False, follow_redirects=False) as client:
        response = client.get(base.rstrip("/") + "/v1/builder/semantic-provider",
                              headers={"Authorization": "Bearer " + token})
    if response.status_code != 200:
        raise ValueError("Owned semantic configuration preflight unavailable")
    body = response.json()
    if (not isinstance(body, dict) or body.get("protocol") != "builder-semantic-provider-v1"
            or body.get("semantic_protocol") != semantic.PROTOCOL
            or body.get("semantic_contract_digest") != semantic.contract_digest()
            or body.get("egress_allowed") is not True or type(body.get("max_output_tokens")) is not int
            or body["max_output_tokens"] != 512 or body.get("provider_request_sent") is not False
            or body.get("read_only") is not True):
        raise ValueError("Owned semantic configuration preflight failed; no inference allowed")
    return {key: body[key] for key in ("protocol", "semantic_protocol", "semantic_contract_digest",
        "requested_model", "expected_response_model", "egress_allowed", "max_output_tokens",
        "provider_request_sent", "read_only")}
