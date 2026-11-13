# B 正式Run固化：实现前盘点

日期：2026-11-06。当前阶段只读盘点，未实现或验收正式固化；等待质量链契约冻结。

## 可复用资产

- `api/auth.py` 的 `Principal/current_principal` 提供可信主体；不新增客户端角色头。
- `api/messages.py:run_reader` 提供读取授权分层，但已审批人/管理员的full读取权限不能等同导出固化权限。建议固化额外限制Run发起人、当前Agent授权与数据集私有归属。
- `api/agent_access.py:allowed` 可复用当前Agent授权判定，预览与确认均重验；正式身份仍受已有配置边界约束。
- `RunInput.messages/fingerprint` 和 `RunEventRow` 为输入及事件权威来源；事件必须完整连续且终态成功，不能从客户端补齐缺失证据。
- `guard/hooks.py:redact_text` 覆盖邮箱、手机号、身份证、银行卡；它只提供已知格式替换，不保证任意秘密已消除。
- `state/db.py:Audit` 支持与固化写入同事务审计；审计只记录ID、策略、摘要和结论，不写原始输入输出。
- `loop/toolbroker.py:hmac_json` 可提供域分离摘要基础；无状态预览token需契约明确有效期与密钥生命周期。

## 必须保留的限制

1. `isolated_datasets` 是fixture-only，独立Base、独立表、测试身份adapter，不能作为正式数据集直接挂载。
2. `runner.persist_run` 仅durable=True写RunInput。inline历史Run可能没有可证明原始输入，必须拒绝固化，不能让浏览器回填。
3. 旧`run.created`一般只有版本名、模型别名和输入指纹，没有revision/config digest；当前Agent版本信息不能冒充历史执行快照。主agent需提供新来源绑定接线，旧证据不足时拒绝。
4. 首批可限定public、纯文本、成功终态，拒绝附件、工具敏感来源、隐藏辅助上下文与未知分级。规则覆盖范围必须在界面显示，用户显式选择与确认不等于自动脱敏合规证明。
5. 预览与确认之间检查来源摘要、事件末序号、输入指纹、策略版本、选字段和身份；变化即409。确认请求必须幂等，不把未知写结果当无副作用重试。

## 推荐持久化边界

预览无状态返回脱敏结果与有期限签名绑定，不落原文/预览草稿；确认重新读取权威来源并重算后，只保存已确认脱敏用例。`QualityCapture`建议包含私有归属tenant/subject/agent、source Run ID/版本、source binding、policy version、sanitized input/expected、幂等键和request digest、创建时间；唯一约束tenant+subject+幂等键。最终字段与接口以冻结契约为准，迁移由主agent编写。

本盘点未启动服务、未调用模型、未修改共享源码、未提交推送。


## 本批实现与定向验证

冻结契约后已实现 `services/runtime/src/runtime/api/quality_capture.py`，包含QualityCapture正式Base模型、预览/确认API及按request_id只读找回回执。预览不落库；确认重算权威来源与主体绑定，表唯一键约束同主体同request_id，重复确认返回既有不可变结果；并发同键只产生一个capture和一条确认审计。共享迁移0019和normal Runtime路由挂载由主agent实现。

首批明确仅支持经过现有model_versions识别的model_free适配器、public、单条纯文本用户输入、成功终态、单轮最终输出。拒绝历史无quality_source、输入缺失/指纹漂移、快照漂移、事件缺口、工具/附件/检索/复杂辅助上下文、非public和隐藏thinking。PII按现有四类规则替换；已知密码/凭据等秘密标记拒绝，不能声称任意业务秘密检测或通用DLP已完成。未选择output时不返回也不保存预期答案。

验证：

- `.venv/bin/pytest -q services/runtime/tests/test_r2_quality_capture.py`：20 passed，1条既有anyio DeprecationWarning，3.87s。
- `.venv/bin/ruff check services/runtime/src/runtime/api/quality_capture.py services/runtime/tests/test_r2_quality_capture.py`：通过。
- `.venv/bin/mypy services/runtime/src/runtime/api/quality_capture.py --follow-imports=silent`：通过。
- UTF-8读取及py_compile通过。执行中shell追加导致新增尾部成为无效字节，已恢复原主体并用Path.write_text完整重写；修复后重新完成上述验证，无损坏文件留存。

20条包含独立临时库API行为测试，以及normal Runtime lifespan的正式迁移建表/路由挂载检查；不把该专项宣称为完整质量链端到端验收。覆盖预览不写、脱敏结果、确认幂等与并发、确认后来源缺失可读旧回执、同键异载荷冲突、越权/跨租户/非用户token、当前撤权、来源及版本漂移、显式同意、隐私422、no-store、只读回执恢复不产生新写入。组合回归与浏览器质量链由主agent统一执行。

仅修改B模块、B专项测试及本报告；未改共享入口/迁移，未真实业务/付费模型/提交推送。
