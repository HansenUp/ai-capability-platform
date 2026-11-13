# R2上下文来源独立审查与修复记录

审查对象：上下文作者的metering/assembler及集成人runner接线；未接真实模型或业务。审查发现两条P1并在主agent授权下修复：外部tool形状消息可绕history分区预算；检索/Skill外置内容读回丢失分区来源可绕对应分区预算。修复作者现为资源agent，后续独立复核由主agent执行，不把作者自测替代独立审查。

## 发现、修复与证据

- 发现一：伪造初始knowledge.search调用及32000字符tool正文时history49/retrieval10686、history上限100原可放行。现初始外部消息默认history，只有真实TOOL_REQUESTED/TOOL_RESULT同对象来源被接受；真实API在模型请求前失败。
- 发现二：真实大检索结果output_ref再read_artifact，原retrieval30/history14130使retrieval上限100放行。现真实同Run canonical32hex外置引用传播来源；正文读回仍受retrieval/skills预算，不信任用户/跨Run/晚到/畸形引用。
- 其余检查：实际system/Skill/retrieval拼接来源可核验；完整工具Schema与reasoning计量；native/media总量unknown且有约束时拒绝；隐式thinking摘要默认truncate，受约束profile拒绝显式LLM压缩和model-calling hooks；预算判断在真实重放不变量通过之后、model.request/run_turn之前；未删除原不可变快照/5xx/重放保护。

最终定向组合87通过、0失败：来源28、原上下文33、资源真实入口12、旧并行/压缩14。mypy两个核心模块、Ruff/format通过。日志与源码摘要位于`../evidence/r2-next-resource-mounts-20261105/`，其中`context-lineage-final-20261106.log`为最终结果。原DoneEvent后回调未运行与1秒exp队列竞态均是测试注入问题，已加强控制并保留失败/零模型调用强断言。

## 剩余边界

计量为实际逻辑输入的具名估算，不是厂商精确token或费用；native内部/媒体上下文不可观测时保持unknown，无约束历史兼容执行不等于完整预算证明。压缩摘要保守计history，read_artifact只传播真实同Run已知外置来源。此补丁没有实现共享工件存储/生命周期或异节点工件恢复，也不构成生产验收。资源/模型/正式质量链其余差异继续由全局清单登记。
