"""HTTP encoding for a server-origin observation proof, never execution authority."""
import base64
import json
import os
import re
import time

from .builder_context_proof import sign_context_proof, verify_context_proof

HEADER = "X-Builder-Context-Proof"


class ContextProofUnavailable(ValueError):
    pass


def key() -> bytes:
    value = os.environ.get("BUILDER_CONTEXT_PROOF_SECRET", "")
    if re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise ContextProofUnavailable("Builder observation proof service is not configured")
    return bytes.fromhex(value)


def make_context_header(plan_input: dict, *, tenant: str, subject: str, session_id: str) -> str:
    proof = sign_context_proof(plan_input, tenant=tenant, subject=subject,
                               session_id=session_id, secret=key(), now=int(time.time()))
    raw = json.dumps(proof, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def verify_context_header(value: str | None, plan_input: dict, *, tenant: str, subject: str) -> dict:
    secret = key()
    try:
        if not isinstance(value, str) or not 1 <= len(value) <= 4096 or re.fullmatch(r"[A-Za-z0-9_-]+", value) is None:
            raise ValueError()
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        def unique(pairs):
            result = {}
            for name, item in pairs:
                if name in result:
                    raise ValueError()
                result[name] = item
            return result
        proof = json.loads(raw, object_pairs_hook=unique)
        return verify_context_proof(proof, plan_input, tenant=tenant, subject=subject,
                                    secret=secret, now=int(time.time()))
    except (ValueError, TypeError, UnicodeError) as exc:
        raise ValueError("Builder observation proof is invalid") from exc
