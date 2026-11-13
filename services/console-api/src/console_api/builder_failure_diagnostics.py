"""Bounded, non-executable explanations for failed planning receipts.

Only fixed Runtime codes cross this boundary. Provider messages, raw model
output, request headers and arbitrary upstream content never enter the receipt.
"""
from __future__ import annotations

import httpx

_REASONS = {
    "BUILDER_MANAGED_LOOP_FAILED": "原受管Runtime运行已结束，本轮没有可确认提案；未自动修补、重推理或保存草稿。可读取原工具过程核对。",
    "BUILDER_CONTEXT_EXCEEDED": "需求、历史和配置超出本地模型的上下文预算。请缩短需求或新建会话；本轮未截断内容、未保存草稿。",
    "BUILDER_PROPOSAL_UNVERIFIED": "规划包含未验证的能力或不兼容配置。请核对当前授权目录与配置；本轮没有可确认提案。",
    "BUILDER_INFERENCE_INCOMPLETE": "本地规划未完整完成，本轮没有可确认提案。不会自动重试。",
    "BUILDER_INFERENCE_TIMEOUT": "本地规划等候或推理已超过本轮时限，没有可确认提案，也不会自动重发。",
    "BUILDER_INFERENCE_CANCELLED": "本轮本地规划已取消，没有可确认提案，也不会自动重发。",
    "BUILDER_TOKENIZATION_FAILED": "本地模型未能提供可信的输入长度信息，本轮没有可确认提案。",
    "BUILDER_POLICY_INVALID": "本地规划策略配置不可用，本轮没有可确认提案。请联系平台管理员核对配置。",
    "BUILDER_MODEL_SELECTION_INVALID": "当前本地规划模型配置不可用，本轮没有可确认提案。请联系平台管理员核对配置。",
    "BUILDER_MODEL_UNAVAILABLE": "本地规划模型尚不可用，本轮没有可确认提案。请联系平台管理员核对模型状态。",
    "BUILDER_OUTPUT_SCHEMA_INVALID": "模型输出未满足配置合同，本轮没有可确认提案。不会自动修补或重试。",
    "BUILDER_PATCH_INVALID": "模型变更未通过配置合同校验，本轮没有可确认提案。不会自动修补或重试。",
    "BUILDER_PATCH_CONFLICT": "模型提出了相互重叠的配置变更，本轮没有可确认提案。请拆分需求后明确重新发起。",
    "BUILDER_PLAN_UNAVAILABLE": "本轮未取得可信规划结果，没有可确认提案，也不会自动重试。",
    "BUILDER_CONTEXT_TIMEOUT": "本轮未能在时限内完成授权目录核对，没有继续调用规划模型，也不会自动重试。",
    "BUILDER_RAG_DOCUMENT_AMBIGUOUS": "需求匹配到多个授权文档。请只指定一个完整文件名；本轮未调用规划模型、未保存草稿。",
    "BUILDER_PENDING_PROPOSAL_CHANGED": "原待确认提案或草稿已变化、过期。请读取当前会话后重新核对；本轮未保存或替换提案。",
    "BUILDER_EXPLICIT_COMMAND_INVALID": (
        "精确指令格式或字段不支持。请按指令帮助提供一条完整指令和严格JSON；"
        "本轮未调用规划模型、未保存草稿。"),
    "BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE": "当前无法核验所选模板或文档。请核对完整名称、模式及当前权限；本轮未调用规划模型、未保存草稿。",
    "BUILDER_PLANNER_TIMEOUT": "本轮规划等待已超过时限，没有可确认提案。不会自动重试；这不代表推理进程已物理停止。",
}
_DEFAULT = "BUILDER_PLAN_UNAVAILABLE"
_LOCAL_ONLY = {"BUILDER_CONTEXT_TIMEOUT", "BUILDER_PLANNER_TIMEOUT", "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
               "BUILDER_PENDING_PROPOSAL_CHANGED"}
_LOCAL_ONLY.update({"BUILDER_EXPLICIT_COMMAND_INVALID", "BUILDER_EXPLICIT_TEMPLATE_UNAVAILABLE"})


def unavailable_result(reply: httpx.Response | None = None, *, local_code: str | None = None) -> dict[str, str]:
    code = local_code if isinstance(local_code, str) and local_code in _REASONS else _DEFAULT
    if local_code is None and reply is not None and reply.status_code == 503 and len(reply.content) <= 65536:
        try:
            body = reply.json()
            detail = body.get("detail") if isinstance(body, dict) else None
            candidate = detail.get("code") if isinstance(detail, dict) else None
            if isinstance(candidate, str) and candidate in _REASONS and candidate not in _LOCAL_ONLY:
                code = candidate
        except (ValueError, UnicodeError, RecursionError):
            pass
    return {"decision": "unavailable", "failure_code": code, "reason": _REASONS[code]}
