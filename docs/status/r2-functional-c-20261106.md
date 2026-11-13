# R2功能收口C：冻结评测集复用预检

已完成服务与定向验证，API/SDK/产品页由父agent与G统一接入后才可计产品闭环。

## 实际缺口与交付

既有冻结集仅限定同Agent，不限定版本，已有回归能够对新版本产生真实子Run。因此没有重复实现跨版本复制或放宽原有绑定。实际缺口是来源、生成模型、提示、评测政策变化时，用户只能在执行后看到RAG_SOURCE_MISMATCH，浪费真实本地生成成本且没有明确下一步。

新增`runtime.quality.reuse.inspect(session, dataset_id, agent_version, principal)`只读预检：本人/同租户/当前Agent授权、冻结摘要、最多100条唯一case与字段形状、支持的候选执行约束；RAG当前来源ACL和索引完整性、重算检索阶段与引用摘要、固定生成模型及评测模型文件、精确提示摘要、语义政策摘要。RAG预检只做检索和模型完整性检查，不运行生成或NLI评分；非RAG用例保留既有同Agent跨版本重跑能力。结束前重新检查令牌、来源与候选快照。

返回`quality-dataset-compatibility-v1`：
- `ready` / `run_regression`：来源及模型/提示兼容，仍必须执行真实回归；绝非评测通过或发布资格。
- `recapture_required` / `capture_current_candidate`：明确变更原因，需对当前候选重新运行、固化与冻结；不静默更改reference、不把新答案冒充人工golden。
- `unavailable` / `resolve_unavailable`：未冻结、损坏、不支持或依赖不可用；401/403/404授权拒绝不吞并。

返回仅case ID、摘要、计数、原因和行动，不暴露输入、期望答案、文档文本、模型本地路径。冻结集和历史报告不改写；回归/发布的现有权威检查不变。

## 文件所有权

- `services/runtime/src/runtime/quality/reuse.py`
- `services/runtime/tests/test_r2_quality_reuse.py`
- 本报告

建议父接入`GET /v1/quality/datasets/{dataset_id}/compatibility?agent_version=...`；G提供当前版本预检、兼容性解释和重新固化入口。返回绑定config/snapshot/policy/dataset摘要，前端身份、版本、数据集变化必须清空旧预检。

## 验证

新增16项测试覆盖同Agent新版本只读复用、模型/提示/来源/评测政策变化、RAG与非RAG转换、policy内嵌摘要、本人/跨租户、未冻结/篡改/畸形/重复/非有限值、依赖不可用不泄漏及授权异常原样传播。连同既有dataset/regression/report定向组合54通过（1条Starlette弃用警告）；最后候选新鲜度复查补充后重新跑16项通过。Ruff和mypy新服务通过。

首次测试14失败来自测试夹具缺失真实RAG配置依赖及verified-user模式，不是产品放宽修复；修正夹具后通过。没有新增模型、数据库迁移、外部调用、提交或推送。跨模型数据集自动迁移仍不支持，本批提供安全的重新固化出口。
