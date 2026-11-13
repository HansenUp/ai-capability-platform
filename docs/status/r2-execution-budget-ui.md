# R2 执行约束：预算与前端交互分轨

2026-11-06；仅本机合成环境，R0–R9路线不变。

关联原型：console.agents.06、console.builder.02；实际输入计量沿用上一批契约，不将配置字节数当Token，不将未知显示为零。

## 交付

- `packages/contract/src/ai_contract/context_budget.py` 抽取总量/七分区/完整性形状校验；Console保存与Runtime共享严格整数1..2000000规则，Runtime保留模型Hook及LLM压缩不可计量时拒绝的约束。
- `ExecutionConstraints.vue` 提供Agent并发、七分区预算、总量上限、完整性要求、严格输出Schema编辑；通过modelValue整份配置浅复制合并，保留未编辑扩展字段。全部编辑须显式保存。
- 无效数字/JSON原文独立保存，`validity`阻止下一步/保存；其他字段变化不清除无效编辑。高级配置同步及加载重置由AgentBuilder集成。
- 配置预算不表示实际占用。真正执行超限/未知拒绝沿用每轮实际输入的服务端校验；Token仍是公开估算器估算，非provider精确计量。

## 定向验证

- `.venv/bin/python -m pytest services/runtime/tests/test_r2_context_metering.py -q`：33通过。
- `.venv/bin/python -m pytest services/runtime/tests/test_r2_context_budget_shared.py -q`：10通过。
- `node --test apps/console-web/tests/execution-constraints.test.mjs`：4通过。
- `apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json`：通过。
- Ruff共享validator及metering通过。
- 新增浏览器测试 `r2-execution-constraints-ui.test.mjs` 三场景：精确保存全部配置与扩展、无效原文跨字段步骤阻断、高级同步和离开不写；由主agent隔离runner集中执行，结果以本批统一验收为准。

操作：打开已有草稿→人设与模型→执行约束填写→发布范围→保存草稿；正式Run的占用与拒绝原因从运行详情核验。未连接真实业务/付费provider/生产；并发和Schema服务端作者独立交付，完整证据由主agent汇总到 `docs/evidence/r2-execution-20261106`。

## 独立审查

并发模块按tenant+Agent guard持久写串行准入，查询非终态Run及冻结policy，包含未配置历史版本的准入锁；等待输入/授权及失租约不释放，终态释放。同事务Run/policy无FK，未发现当前该处阻塞。MySQL真实环境尚未验证，不能以SQLite结果替代。

本分轨不代表39项Console完整通过或R2整体完成；预算精确provider计量/媒体和原生隐藏输入仍保留边界。

主agent集成结果：最终浏览器 `browser-final-v2.log` 11/11通过，其中本文件3项编辑交互契约全部通过；实际正式Run另覆盖预算拒绝/Schema状态/并发拒绝回执和本人ACK。已有高级配置坏形状与分区校验、Schema帮助已补；不把这3项HTTP契约浏览器当真实业务接入。
