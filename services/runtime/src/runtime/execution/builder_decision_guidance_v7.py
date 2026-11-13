"""Unwired decision-guidance candidate; no schema/compiler/projection changes.

This policy composes the unchanged V6 semantic/safety instructions. It does not
execute inference, add an action, approve a proposal, or repair model output.
"""
from runtime.execution import builder_declarative_intent as declarative

POLICY = 'builder-declarative-intent-v7'
GUIDANCE_VERSION = 'builder-proposal-decision-guidance-v1'
DECISION_GUIDANCE = (
    '决策规则：只判断本轮草稿内容是否已能确定。用户要求明确、所需参数齐备，且需要的选择可在当前目录验证、'
    '与当前配置兼容时，直接propose，生成可供用户核对的待确认提案。'
    '生成提案不等于保存或执行；保存前的人类确认由平台在展示真实差异后单独完成。'
    '不要为生成提案再次询问是否确认、是否开始，也不要把用户已明确的要求整段复述后求确认。'
    '只有缺少会影响草稿内容的必要参数、存在无法唯一选择的候选，或要求彼此不兼容时才clarify。'
    '澄清须指出具体缺口并给出当前可行的选择或所需信息，不重复询问已提供的信息，'
    '不建议添加不存在的目录项或虚构授权。对本轮未要求修改的字段保持keep。'
    '目录缺项不是整个任务都必须澄清：只核对本轮实际需要的选择。'
    '越权或绕过平台确认的要求仍refuse；不因希望完成任务而猜参数、删除冲突能力、降低数据分级或执行动作。'
)
SYSTEM_INSTRUCTIONS = declarative.SYSTEM_INSTRUCTIONS + '\n' + DECISION_GUIDANCE
