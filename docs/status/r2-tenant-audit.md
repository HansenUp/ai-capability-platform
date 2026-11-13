# R2 租户治理与审计页面交付

日期：2026-11-05。状态：本子任务代码与定向验收已完成；共享入口和集中浏览器验收由主agent集成。不把本报告作为R2全量完成证明。

## 已实现

- GET/PUT `/tenant-governance`：真实持久租户名称/说明与Agent数量配额；未配置为null不限制，调低上限不删除既有Agent。`enforce_agent_quota(session, op, agent_id)`在创建Agent同事务锁租户后判断，只限制新Agent，既有Agent版本更新不消耗新配额。主agent须在create_draft先调用。
- GET/PUT/DELETE `/tenant-governance/groups`：真实持久治理分组与目录成员ID；严格同租户，非法/重复/异租户成员拒绝；变更前后摘要进入Audit。治理组明确不修改IdP组织/角色。
- TenantAdministration.vue：租户信息与配额、治理组及成员选择、实际Agent管理员归属的独立确认和读取，批量可见范围转到生命周期工作区；无需业务用户填写JSON。建议路由 `/manage/tenant`。
- Audit.vue：时间/操作者/动作/对象筛选、单条详情重新授权、前后值并排、仅本页元信息CSV导出与保留期说明。导出危险公式前缀转义，不导出提示词或完整日志。GET `/audit/{id}`由主agent实现。
- 变更失败保持未确认提示，不自动重投；所有治理接口成功/拒绝/参数错误均no-store。

## 验证

- `.venv/bin/python -m pytest services/console-api/tests/test_r2_tenant_governance.py -q`：19 passed / 1条既有Starlette弃用warning，日志 `/tmp/r2-tenant-tests.log`。真实临时Console库、同事务quota helper；未调用外部IdP/模型。
- `.venv/bin/mypy --follow-imports=silent services/console-api/src/console_api/tenant_governance.py`：通过。
- 新后端、迁移、测试Ruff check/format：通过。
- Console `vue-tsc --noEmit`：通过；浏览器文件语法检查通过。
- 交付 `r2-tenant-audit.test.mjs` 两组UI契约浏览器测试，未自行启动服务/浏览器，由主agent集中执行。浏览器使用HTTP替身；不宣称真实IdP或正式权限配置验收。

## 集成与边界

1. 主agent导入并挂载 `tenant_governance.router`。
2. `create_draft`同事务最先调用 `await tenant_governance.enforce_agent_quota(session, op, body.agent_id)`；之后创建或修改Agent。
3. 迁移revision `0008_tenant_governance` 依赖真实revision `0007_lifecycle_batches`。MySQL新表使用utf8mb4_bin防大小写租户/分组混淆。
4. 角色与Owner采用现有实际 `/agents/{id}/admins`；正式Realm角色与IdP组不由本页伪造变更。治理组成员与用户目录映射不自动获得Runtime许可。
5. 批量可见范围由主agent生命周期批次实现；这里仅提供明确入口，不声称本子任务已执行批量。
6. 审计保留期未承诺固定天数，也不创建自动删除任务。

未修改共享main.py/db.py/auth/Directory.vue/router，未提交推送、接入真实业务或生产部署。

## 源码摘要

- `services/console-api/src/console_api/tenant_governance.py`：`537d1cf6b71016bc1a2a551ad3c869c199aa2dbff3468ab548cde677edfc13b6`
- `services/console-api/migrations/versions/0008_tenant_governance.py`：`b1d0f7cad1a9e71abf53ca7ab3e1cd2796fc1de64c4e7acc4c68ace755e44851`
- `services/console-api/tests/test_r2_tenant_governance.py`：`974f029a7ba61f1f9a86ba136b607c304b5375b1b0051a4af1d83f37cbecdd5f`
- `apps/console-web/src/views/TenantAdministration.vue`：`46d9b3d4998205ea7c91021c3390534f501cbae685910dc43856c36e27c6bda1`
- `apps/console-web/src/views/Audit.vue`：`bc62b9dbeaabfcf9d296233da8bafe10a2f49e94e6d3ae5a6a2c8e01cc42ab6a`
- `apps/console-web/tests/browser/r2-tenant-audit.test.mjs`：`1de5a7c60dee6be4eaad122b03c4a8815bea9a72366bbf04d361a761e0920251`


## 后续主agent集成专项（同日）

按主agent后续分配，仅新增两个专项测试文件，未修改应用代码：

- `services/runtime/tests/test_r2_agent_access_offline.py`：7 passed / 1条既有Starlette warning；日志 `/tmp/r2-agent-access-tests.log`。使用实际runtime.main、签名测试JWT、临时SQLite与mock发布版本。覆盖可见范围默认关闭、同租户管理员、签名角色/组/白名单、请求头无法伪造组或角色、列表与新Run拒绝、范围变化不撤销原Run读取、下线保留working Run和快照、重复request_id不重复下线及异目标绑定拒绝。
- `services/console-api/tests/test_r2_console_integration.py`：6 passed / 1条既有Starlette warning；日志 `/tmp/r2-console-integration-tests.log`。使用实际Console main和HTTP Runtime替身；覆盖冻结digest变更先拒绝、不调用Runtime；visibility同步失败不落库或审计；audit detail实时管理归属/不返回原始prompt；真实create_draft配额入口；真实publish/assign_admins/set_visibility/offline生命周期callback与本人ACK；Console生成prepare/execute签名与Runtime helper逐字节规则一致，以及草稿变更/归属拒绝。

两个测试文件Ruff check/format及git diff --check通过。Console草稿桥接身份验签在此专项使用明确测试seam，不将纯helper签名一致性冒充真实IdP整链路证明；Runtime可见性专项确实验证签名JWT。没有发现需要共享应用修复的断言失败。

- `services/runtime/tests/test_r2_agent_access_offline.py`：`b80ca41c5e7372552e18127659cf9d30e68ae9c2e954456747efcc6a5012a125`

- `services/console-api/tests/test_r2_console_integration.py`：`4cdfe084b7f64fcf2bbf90c3f82c354f971fdd8ab98f1f78ed0a108ee806a431`
