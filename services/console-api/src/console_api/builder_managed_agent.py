"""Platform-owned Builder identity; this descriptor never grants permissions.

The conversation adapter and actual target service enforce every operation.
No client/model may replace this policy or obtain a confirmation tool from it.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .auth import Operator, Role, require
from .builder_contracts import payload_digest
from .capability_catalog import CatalogRoute

router = APIRouter(route_class=CatalogRoute, tags=["Managed Builder"])


def descriptor() -> dict:
    policy = {
        "id": "platform-agent-builder",
        "version": "builder-conversation-v3",
        "name": "Agent 搭建助手",
        "platform_managed": True,
        "user_editable": False,
        "purpose": "Propose and refine draft snapshots, including explicit user commands, under the current user's authority.",
        "context_operations": ["read_current_target", "read_owned_pending_proposal", "discover_current_authorized_resources"],
        "proposal_operations": ["propose_draft_snapshot", "revise_owned_pending_draft_snapshot",
                                "propose_explicit_user_command"],
        "explicit_user_commands": {"set_fields": ["system_prompt", "model_alias", "harness", "config"],
                                   "merge_config": True, "create_templates": ["rag", "model"],
                                   "planning_model_called": False, "selection_is_authorization": False},
        "model_executable_writes": [],
        "human_confirmation_required": ["save_draft"],
        "self_approval_allowed": False,
        "recursive_creation_allowed": False,
        "authorization": "current ADMIN, tenant/user ownership, target assignment and current resource authorization",
        "runtime_qualification": ("Free-form planning uses the active Runtime planner; explicit commands do not. "
                                  "Neither route is model qualification evidence."),
        "runtime_agent_registration": "planner adapter; not an AgentVersion publication or generic autonomous tool loop",
        "unsupported_conversational_actions": ["debug", "capture", "regression", "publish", "rollback"],
    }
    return {"protocol": "managed-builder-definition-v1", **policy, "definition_digest": payload_digest(policy)}


@router.get("/builder/agent")
async def read_definition(op: Operator = Depends(require(Role.ADMIN))) -> dict:
    return descriptor()
