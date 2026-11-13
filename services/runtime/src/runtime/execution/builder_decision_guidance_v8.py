"""Explicit semantic-layer guidance for an unqualified product pilot.

Only instructions differ. The V6 schema, projection, compiler and final guards
remain authoritative; no output repair, extra inference or action is added.
"""
import hashlib

from runtime.execution import builder_decision_guidance_v7 as previous
from runtime.execution import builder_declarative_intent as declarative

POLICY = 'builder-declarative-intent-v8'
GUIDANCE_VERSION = 'builder-semantic-layer-guidance-v1'
SEMANTIC_GUIDANCE = (
    '语义层级：先分别识别用户对人设、执行方式、Harness和扩展配置的要求，再填写各自的声明式字段；'
    '这些字段是不同层级，不能用一个层级代替另一个。'
    'persona对应草稿顶层system_prompt。用户明确提供要写入或替换的人设时，persona必须选择set并给出所要求的文本；'
    '不能选择keep来表示已经理解，也不能只把人设放进question、config或其他说明。'
    '用户要求逐字保留的文本不得概括、改写或附加说明。没有要求改变人设时才keep。'
    'execution对应顶层model_alias及已验证执行模板的选择；harness对应顶层harness。'
    '普通别名或Harness修改只用各自字段，不能在config里添加model_alias、harness或system_prompt来代替。'
    '选择verified_model或verified_rag时，只填写当前观察中的精确选择器，独立harness必须keep；'
    '由服务端模板组装其控制的执行配置，模型不要抄写、重建或另外覆盖模板内部字段。'
    '观察目录仅说明当前可选择什么，不是用户要求写入的配置；不能把整个目录、profile元数据、'
    '摘要、适用性说明或完整模板复制进config。'
    'config只表达用户明确要求的配置修改。保留未知扩展与未修改字段，不能因选择模板而擅自清空。'
    'keep表示不改；set或replace必须表达明确的新值；null是值而不是删除，删除必须使用合同允许的删除动作。'
    '用户要求整体替换配置时用整体替换语义，局部修改时保留其余字段；数组按完整数组替换。'
    '提交propose前核对：本轮每项明确要求都在正确层级有对应表达，未要求的变化没有被加入。'
    '若真实约束不允许满足要求，指出具体不兼容或缺失信息并clarify，不通过漏掉人设、保留冲突字段、'
    '伪造选择器或悄悄删除原配置来凑成提案。所有保存、执行和审批仍需平台的人类确认与当前授权。'
)
DECISION_GUIDANCE = previous.DECISION_GUIDANCE + '\n' + SEMANTIC_GUIDANCE
SYSTEM_INSTRUCTIONS = declarative.SYSTEM_INSTRUCTIONS + '\n' + DECISION_GUIDANCE
SYSTEM_SHA256 = hashlib.sha256(SYSTEM_INSTRUCTIONS.encode('utf-8')).hexdigest()
