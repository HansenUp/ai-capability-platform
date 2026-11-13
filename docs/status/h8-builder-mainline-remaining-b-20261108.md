# 对话Builder当前主线剩余出口（AB-01–08只读审查）

本次仅核当前服务与产品入口，不新增测试、不改冻结Runtime候选、不触发模型。已实现的是自然语言规划草稿＋服务端差异确认保存，以及同session的显式调试、质量、发布面板；不能据这些面板齐全宣称自然语言可调用全生命周期动作。V6实际NLP-RAG及fresh14准入仍由当前作业单独裁定，不用历史v4一次成功替代。

## 仍阻断原需求的前三项

1. **调试、固化、回归、发布/回滚尚不是可调用的对话动作。** `builder_managed_agent.descriptor()`明确unsupported_conversational_actions包含debug/capture/regression/publish/rollback，model_executable_writes为空；`builder_conversation.plan()`只产生clarify/refuse或四字段draft，经create_proposal进入人类保存，没有B2动作路由。当前用户必须点击BuilderSessionDebug的登记/执行/ACK、BuilderQualityCapture/Regression的预览/确认/冻结/回归，以及嵌入AgentLifecycle的发布灰度确认。这些是真实API和页面能力，不是自然语言“帮我测试/固化/上线”已能编排执行。下一出口应先补受限语义动作提议与服务端动作卡：用户逐项明确确认后复用现状态机与当前token，不开放模型confirm/审批，不重造Runner。覆盖AB-05/06及原B2“通过对话完整创建链”的未完成部分。

2. **未保存的新Agent没有工具与Skill的真实可选目录。** `builder_capabilities.tools/skills`在baseline=None时明确unsupported，原因是现权限/依赖策略要求已保存target。自然语言一开始要求带工具/Skill时，当前规划无法用真实目录完成该首份草稿，不能把用户提供的名字当授权选择。已保存后可读当前目录再提出下一轮修改，因此可用出口是先让用户明确保存基础草稿，再发现能力并二次确认；现仍缺这段显式可理解的编排/交接。进一步新建前发现必须复用实际create-context授权合同，不能为了查目录悄悄保存。新create-context已验证本地模型picker服务不补足工具/Skill缺口。覆盖AB-01/02/08；这不是生产外依赖，也不能静态列“平台全部工具”绕过。

3. **聊天的RAG选择仅覆盖最近一份文档，无法指定其他已有授权文档。** `runtime.execution.builder_rag_candidates._collect()`固定catalog(limit=1)，独立reader不接受doc/query selector，观察最多这一个doc的keyword/neural_generation两个ref。用户明确要用另一份已有授权TXT时，当前模型没有对应可验证ref，必须澄清或转人工picker；不能把最近文档冒充指定文件。人工BuilderRagProfiles的documents目录最多5份、可按document_id选择模板，故这里存在真实表单/对话能力差异。下一出口是有界、只读、当前human授权的文档查询/选择，再构造选中文档的固定模板观察；不建立索引、不猜pin、不自动fallback。覆盖AB-01/07/08。V6首轮若对最近文档通过，也不消除此选择范围缺口。

## AB出口核对

| 项目 | 当前实现与边界 |
| --- | --- |
| AB-01 | 真实授权目录、模型模板、clarify/failed回执已有；新建工具/Skill与多文档选择受上述范围限制。澄清质量仍须独立模型准入，不能把decision=clarify等于问题可操作。 |
| AB-02 | 人类确认后的真实草稿创建/修改、完整字段/扩展保留与表单打开已有有界真实证据；当前候选语义可靠性需V6独立裁定，旧NO_GO保留。 |
| AB-03 | 持久turn/action、request_id、revision/CAS、未知只读恢复及startup取消出口已实现。它们不授权自动重试，也不证明任意多轮会话无限可用（显式50turn预算仍在）。 |
| AB-04 | 当前ADMIN、人/tenant/目标归属、签名观察与当前资源ACL、模型不能自确认已实现；合成拒绝证据不泛化完整提示注入/生产身份安全。 |
| AB-05 | 同session真实debug/Run来源/显式固化/新回归已有页面链；自然语言动作编排尚未实现，见第一项。 |
| AB-06 | 原质量闸门、版本来源绑定、人类发布/灰度/回滚及unknown恢复继续有效；仍靠显式页面动作，不能称对话直接发布。 |
| AB-07 | 本地独立生成的四步表单/对话完整配置等价及各自独立质量/灰度链已有真实报告；人工神经RAG链已有，真实NL-RAG当前另验，不能跨用报告或泛化全部能力。 |
| AB-08 | 旧builder-b1-coverage-20261107.json仍是B1历史快照，内含已过时pending；当前需要父统一覆盖账本逐能力更新，不能单凭该旧表或控件数量判全能力完成。上述三项必须显式列partial。 |

来源：当前builder_managed_agent.py、builder_conversation.py、builder_capabilities.py、builder_quality.py、Runtime builder_rag_candidates.py；BuilderAssistant.vue与BuilderSessionDebug/Quality/Release入口；原需求conversational-agent-builder-plan-20261107.md第1/5节；h8-manual-natural-equivalence-a-20261108.md与h8-builder-rag-mainline-c-20261108.md。仅为当前主线可达功能审查，不重写全局状态、不提出新泛化测试支线。
