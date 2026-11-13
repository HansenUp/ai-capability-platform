# F：当前主体候选元数据API

2026-11-06。对应主线阻断：质量工作台原先要求用户手填候选配置指纹，无法从产品内取得与真实回归一致的权威摘要。新增只读接口供页面显式读取当前主体授权版本，不替用户执行回归或发布。

## 交付

`GET /v1/quality/agents/{agent_id}/versions/{version}/context`，agent_id长度1–64、version长度1–32。仅返回agent_id、agent_version、status、config_digest、snapshot_digest、rollout_percent六字段；两个摘要直接调用quality.common，与回归/来源绑定协议一致。响应模型严格拒绝额外字段，状态为draft/published/retired，放量比例0–100。

使用current_principal验证签名身份，再用common.human及common.authorize_agent检查当前human/Agent可见范围和精确租户版本；每次重新查询ACL，不能用Console角色头或query身份覆盖。不存在版本、跨租户或未授权均404最小披露；服务账户不得冒充human。QualityRoute统一no-store、Vary:Authorization和不回显参数的422。

不返回提示词、配置正文、模型别名、令牌或ACL主体。GET不写Run、审计、状态或版本修订，不调用模型网关。包括非模型自由草稿在内，获授权元数据可读不意味着可执行、模型可信或质量合格；最终回归与发布仍沿既有门槛重验。

## 定向验证

11项签名身份HTTP测试通过，1既有Starlette warning；覆盖精确版本/摘要、非模型自由草稿无网关或业务写、冒用Console头/参数拒绝、同token撤权、跨租户/不存在版本、服务账户、未登录及长度隐私错误。Ruff通过；仓库contract源码MYPYPATH下1模块mypy通过。

日志：docs/evidence/r2-mainline-20261106/f-quality-context-tests.log、f-quality-context-ruff.log、f-quality-context-mypy.log。测试使用私有SQLite环境造版本和ACL，仅验证API语义，不作为业务端到端产品操作证据。

## 集成责任与边界

root负责将quality_context.router注册到runtime.main，导出OpenAPI/SDK及集中组合验收。E页面显式应用用户身份再读此接口，使用服务端返回版本/摘要，查询参数不授予资格。F未修改共享入口/SDK/页面/全局清单，未启动独立服务或跑全仓，未提交推送。
