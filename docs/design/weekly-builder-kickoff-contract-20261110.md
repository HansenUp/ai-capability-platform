# 本周首批共享合同与执行出口

当前批次目标：先补必要澄清/精确更正与最小受管确认结果消费，再实际集成新文本场景。属于本周17项计划，不扩完整生命周期工具或远端RAG。用户已授权3子agent执行；自动化PAUSED保持。

## 已有真实处理链

| 动作 | 当前处理入口 | 本批约束 |
|---|---|---|
| 原文语义规划/纯预览 | builder_semantic_service_v1.plan、make_preview、版本注册表 | 当前v3/v4原合同不改摘要；新合同必须显式版本，旧来源照旧验证 |
| 当前发现 | builder_capabilities、builder_managed_tools、Runtime builder_managed_runs.start | 当前身份/目标/来源重验；模型调用由父单lane控制 |
| 提案 | builder_sessions.create_proposal |完整快照/CAS/幂等；提案不是保存 |
| 人工确认保存 | builder_sessions.confirm→draft_service.save_draft | 唯一写方；不向模型开放confirm或审批人身份 |
| 原回执读取 | builder_sessions.read_receipt、owned_action、owned_session | 当前主体/目标授权重验；返回权威状态，不推断未发生副作用 |
| 受管执行 | Runtime builder_managed_runs→runner→ManagedBuilderHarness→ToolBroker | 复用已有真实链；不能以新Console helper替代 |
| 调试/固化/回归 | builder_debug、builder_quality、builder_workflow | 本周继续产品控件交接及原回执恢复，不要求全套模型自动工具衔接 |
| 本地RAG模板 | builder_rag_profiles→当前Runtime本地模板 | 固定本地模型，新文档/索引来源/报告，单独实际验收 |
| 发布/灰度/回滚 | Console main.py既有生命周期服务与当前页面 | 当前报告匹配/权限/显式用户确认，不另建发布状态机 |

## 本批接口冻结原则

A：澄清仅由原人类回复补齐；更正需要明确字段范围、原来源和supersedes绑定。完整配置与未改扩展保持；模型输出和派生结果区分。协议变化新增显式版本，不更改旧v4摘要或自动迁移旧witness。

B：已有人类保存Action是业务权威，新增消费只读该原Action与目标当前权威结果。每次核tenant/user/session/target/version/digest和授权。未确认/取消/过期/失败/unknown不能当saved；已完成回执也不是后续执行授权。先核真实受管回调缺口，不新增保存dispatcher。

父：共享Contract、版本注册、main/router、SDK、DB/迁移和全局清单唯一作者。A/B先提交确切文件清单，父确认后才能修改。C独立判据冻结且实现依赖满足后再设ready。运行模型前先软件验证并登记lane owner、case与版本。

## 首批出口

1. C冻结新场景；父确认文件认领及现有handler映射。
2. A交付有来源的澄清/更正实现及定向验证；B交付兼容/原回执消费实现及定向验证。
3. 父统一接线，C独立复核，再安排单次新模型/UI场景；未实际执行不计产品通过。

当前仅启动基线核对、三路只读定位及独立判据冻结；已跑68项当前Console定向基线通过，非新模型或整链验收。具体任务状态和证据以周账本为准。

## 新版本更正合同决策

C独审已确认旧历史可选资格不能放宽。新版本采用create/update显式区分，四项changed与keep必须恰好覆盖：keep只绑定当前服务端基线字段摘要；changed只引用当前合法human/连续clarify原文，并用supersedes关联旧字段来源。缺失不是keep，新建没有基线不能keep。原有v3/v4的wire、校验及摘要保持不变。

本周config先支持keep或明确完整replacement，不做暗中merge：replacement必须由完整原文JSON严格解析，展示全部差异；若缺少应保留扩展，要求用户补全或明确变更，不静默补键。更小的路径patch作为另行冻结合同，不混入首版。

512输出内优先使用事先冻结的短来源ref/span/pointer；人类完整历史和原值保持。语义角色/更正意图仍是未验证模型主张，最终完整差异人工确认与当前资源/CAS分别重验。新合同只在软件校验与新显式版本接线后调用模型；不能先改默认或拿旧R03重试。

原受管Run已终止时采用parent Run/原Turn/Action/候选摘要绑定的显式新只读消费Run，原终态保留。当前B首切片仅提供只读观察与严格消费校验；父后续接Runtime原Broker路径及来源proof，工程helper本身不算WK-06通过。
