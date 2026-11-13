"""Short-lived Console-origin proof, never a human or execution authorization.

Callers pass their validated PlanInput dumped with defaults expanded. Verification
permits replay only for the same exact input and scope within the short clock
window. It does not establish catalog freshness or grant permission to save/run.
No environment lookup, token persistence, or external I/O occurs here.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
from typing import Any

VERSION = 'builder-context-proof-v1'
MAX_AGE_SECONDS = 90
MAX_FUTURE_SECONDS = 15
_FIELDS = {'version', 'input_digest', 'tenant', 'subject', 'session_id', 'issued_at', 'signature'}
_HEX64 = re.compile(r'[a-f0-9]{64}')
_SID = re.compile(r'(?:[a-f0-9]{32}|[a-f0-9]{64})')
_ERROR = 'Builder context proof invalid'


class ContextProofError(ValueError):
    """Malformed, mismatched, unauthenticated, or expired proof."""


ProofError = ContextProofError


def _fail() -> None:
    raise ContextProofError(_ERROR)


def _json(value: Any, depth: int = 0) -> None:
    if depth > 64:
        _fail()
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                _fail()
            _json(item, depth + 1)
    elif type(value) is list:
        for item in value:
            _json(item, depth + 1)
    elif type(value) is float:
        if not math.isfinite(value):
            _fail()
    elif value is not None and type(value) not in (str, bool, int):
        _fail()


def _canonical(value: Any) -> bytes:
    try:
        _json(value)
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ContextProofError(_ERROR) from None


def _digest(plan_input: dict[str, Any]) -> str:
    if type(plan_input) is not dict:
        _fail()
    return hashlib.sha256(_canonical(plan_input)).hexdigest()


def _scope(tenant: str, subject: str, session_id: str, secret: bytes, now: int) -> None:
    if type(secret) is not bytes or len(secret) < 32 or type(now) is not int or now < 0:
        _fail()
    if type(tenant) is not str or not 1 <= len(tenant) <= 64 or tenant.strip() != tenant:
        _fail()
    if (type(subject) is not str or not subject.startswith('human:') or not 7 <= len(subject) <= 134
            or not subject[6:].strip() or subject.strip() != subject):
        _fail()
    if type(session_id) is not str or _SID.fullmatch(session_id) is None:
        _fail()


def sign_context_proof(plan_input: dict[str, Any], *, tenant: str, subject: str,
                       session_id: str, secret: bytes, now: int) -> dict[str, Any]:
    """Sign exact expanded JSON input; a >=32-byte random server key is required."""
    _scope(tenant, subject, session_id, secret, now)
    claims = {'version': VERSION, 'input_digest': _digest(plan_input), 'tenant': tenant,
              'subject': subject, 'session_id': session_id, 'issued_at': now}
    signature = hmac.new(secret, _canonical(claims), hashlib.sha256).hexdigest()
    return {**claims, 'signature': signature}


def verify_context_proof(proof: dict[str, Any], plan_input: dict[str, Any], *, tenant: str,
                         subject: str, secret: bytes, now: int,
                         expected_session_id: str | None = None) -> dict[str, Any]:
    """Return authenticated claims; all failures share one non-sensitive error."""
    if type(proof) is not dict or set(proof) != _FIELDS:
        _fail()
    sid = proof.get('session_id')
    _scope(tenant, subject, sid, secret, now)
    stamp, signature, digest = proof.get('issued_at'), proof.get('signature'), proof.get('input_digest')
    if (type(stamp) is not int or stamp < 0 or type(signature) is not str or _HEX64.fullmatch(signature) is None
            or type(digest) is not str or _HEX64.fullmatch(digest) is None):
        _fail()
    if (proof.get('version') != VERSION or proof.get('tenant') != tenant or proof.get('subject') != subject
            or stamp > now + MAX_FUTURE_SECONDS or now - stamp > MAX_AGE_SECONDS):
        _fail()
    if expected_session_id is not None:
        if type(expected_session_id) is not str or _SID.fullmatch(expected_session_id) is None or sid != expected_session_id:
            _fail()
    claims = {key: proof[key] for key in _FIELDS if key != 'signature'}
    expected = hmac.new(secret, _canonical(claims), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected) or not hmac.compare_digest(digest, _digest(plan_input)):
        _fail()
    return claims
