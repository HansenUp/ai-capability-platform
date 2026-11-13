"""B0 delegated-action checks, not an HTTP authorizer or execution permit.

Only trusted server adapters may construct CurrentAuthority or supply pending records.
Every call must reload current identity, four policy sets and target revision. A pending
record must be fetched from a server-owned store; model/client supplied records are
never accepted. B1 must add atomic consume + durable receipt at dispatch: this pure
contract deliberately does not promise single use, idempotency, or authorization
across a time-of-check/time-of-use boundary.
"""
from dataclasses import dataclass
from enum import Enum
from math import isfinite
from typing import Callable

from .builder_contracts import BuilderAction, BuilderToolCall, payload_digest


class BuilderAuthorizationError(ValueError):
    """Fail-closed refusal, with no execution or persistence side effects."""


class PendingState(str, Enum):
    PENDING = "pending"
    EXECUTING = "executing"
    UNKNOWN = "unknown"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class CurrentAuthority:
    """Fresh server-derived policy snapshot; never deserialize this from tool args."""
    tenant_id: str
    user_id: str
    user_actions: frozenset[BuilderAction]
    tenant_actions: frozenset[BuilderAction]
    builder_actions: frozenset[BuilderAction]
    resource_actions: frozenset[BuilderAction]

    def __post_init__(self):
        if type(self.tenant_id) is not str or type(self.user_id) is not str or not self.tenant_id.strip() or not self.user_id.strip():
            raise BuilderAuthorizationError("missing authenticated subject")
        for actions in (self.user_actions, self.tenant_actions, self.builder_actions, self.resource_actions):
            if not isinstance(actions, frozenset) or any(type(a) is not BuilderAction for a in actions):
                raise BuilderAuthorizationError("policy must contain explicit known actions")


@dataclass(frozen=True)
class ActionBinding:
    tenant_id: str
    user_id: str
    request_id: str
    action: BuilderAction
    agent_id: str | None
    version: str | None
    expected_revision: int | None
    payload_digest: str


@dataclass(frozen=True)
class PendingConfirmation:
    confirmation_id: str
    binding: ActionBinding
    issued_at: float
    expires_at: float
    state: PendingState = PendingState.PENDING

    def __post_init__(self):
        if not self.confirmation_id or type(self.state) is not PendingState:
            raise BuilderAuthorizationError("invalid server pending record")
        if any(type(t) not in (int, float) or not isfinite(t) for t in (self.issued_at, self.expires_at)):
            raise BuilderAuthorizationError("invalid confirmation clock")
        if self.expires_at <= self.issued_at:
            raise BuilderAuthorizationError("invalid confirmation lifetime")


def bind_action(call: BuilderToolCall, authority: CurrentAuthority) -> ActionBinding:
    """Bind all arguments as canonical JSON, including request/target/CAS, not prose."""
    if not isinstance(call, BuilderToolCall):
        raise BuilderAuthorizationError("validated tool call required")
    # Inspect Python values before JSON serialization can coerce bytes/sets.
    # Only the declared action enum has an explicit wire conversion.
    raw = call.model_dump(mode="python")
    if type(raw.get("action")) is BuilderAction:
        raw["action"] = raw["action"].value
    payload_digest(raw)
    call = BuilderToolCall.model_validate(raw)
    if call.action not in (authority.user_actions & authority.tenant_actions & authority.builder_actions & authority.resource_actions):
        raise BuilderAuthorizationError("action denied by current policy intersection")
    return ActionBinding(
        authority.tenant_id, authority.user_id, call.request_id, call.action,
        call.agent_id, call.version, call.expected_revision,
        payload_digest(call.model_dump(mode="json")),
    )


def verify_confirmation(
    *, confirmation_id: str, call: BuilderToolCall, authority: CurrentAuthority,
    current_revision: int | None, now: float,
    load_pending: Callable[[str], PendingConfirmation | None],
) -> ActionBinding:
    """Validate human endpoint acknowledgement against a fresh server-owned record.

    The caller authenticates the human endpoint and obtains current_revision from
    the tenant-scoped target (0 means absent/create-only). This function must never
    be offered as a model-callable tool. Returned binding is only a check result;
    B1 execution must atomically consume the record and enforce CAS again.
    """
    if not isinstance(confirmation_id, str) or not confirmation_id:
        raise BuilderAuthorizationError("server confirmation identifier required")
    if type(now) not in (int, float) or not isfinite(now):
        raise BuilderAuthorizationError("invalid current clock")
    actual = bind_action(call, authority)  # fresh policy check, even with old confirmation
    pending = load_pending(confirmation_id)
    if not isinstance(pending, PendingConfirmation) or pending.confirmation_id != confirmation_id:
        raise BuilderAuthorizationError("pending confirmation not found")
    if pending.state is not PendingState.PENDING:
        raise BuilderAuthorizationError("confirmation is not pending; reconcile existing receipt")
    if not pending.issued_at <= now < pending.expires_at:
        raise BuilderAuthorizationError("confirmation expired or not yet valid")
    if actual != pending.binding:
        raise BuilderAuthorizationError("confirmation subject, target or action changed; propose again")
    if actual.expected_revision is not None:
        if type(current_revision) is not int or current_revision < 0 or current_revision != actual.expected_revision:
            raise BuilderAuthorizationError("target revision changed; reload and confirm again")
    return actual
