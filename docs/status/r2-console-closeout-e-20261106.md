# E：Console权限与异常闭环定向交付

日期：2026-11-06。范围：R2 Console39项后端权限与未知写边界；本机SQLite真实迁移/账本，外部Runtime回调为显式替身，不是正式IdP/MySQL/生产验收。

## 发现、修复与文件归属

1. 共享main审计列表/search仅按tenant过滤并返回detail，而详情重验Agent归属，未分配/撤权ADMIN可绕详情边界读取对象与前后摘要；生命周期列表也未复用详情_batch当前归属检查。E向主agent报告，主agent独占修复main：ADMIN列表只含当前归属agent.*，在limit/cursor前过滤；详情对无权对象统一404；TENANT_ADMIN保持同tenant完整；batch列表逐项授权过滤。E未修改main。
2. auth.operator此前接受显式空身份、控制字符、超出数据库列宽值和重复身份头。新增固定401拒绝，错误不回显原身份，保持缺省本机开发身份兼容，未将可信头解释成正式用户认证。
3. lifecycle执行回调原把所有4xx（包括可能远端已提交后的409）标not_applied。改为仅401/403/404/422前置拒绝可记REJECTED；409/其它未知保留UNKNOWN与claim，必须只读观察与本人ACK，不自动重发。旧fixture拒绝码409改明确422，原拒绝不重试/ACK断言未删除；另新增callback先写真实DB后409的断言，证明已接受效果不被错误宣称未发生。
4. tenant_governance当前租户过滤、TENANT_ADMIN边界、同tenant DirectoryUser成员验证、事务配额锁已有，未发现需本批新改的同级缺陷，保留源码不重写。

## 角色与界面接线事实（供G）

- /tenant-governance及/groups仅TENANT_ADMIN；USER/ADMIN 403。治理组不修改IdP或Runtime令牌组。
- /agents与/agents/{id}/admins最低ADMIN；GET admins需当前分配，PUT admins需TENANT_ADMIN。展示Owner不是实际管理归属。
- /audit、/audit/search最低ADMIN；ADMIN仅当前分配Agent审计，非Agent对象隐藏；租管可读同tenant。详情未知/越权404；旧日志无before/after不得反推。
- /lifecycle-batches最低ADMIN且本机功能开；列表/详情/重放均当前归属重验，assign_admins另外需TENANT_ADMIN。执行未知时observe不能证明因果提交，ACK仅确认当前观察并释放claim。
- 401/403/404视图应清旧敏感内容；409不一概当无效果，特别跨服务发布。界面不能靠隐藏按钮代替后端授权。

## 定向验证

命令：`.venv/bin/python -m pytest services/console-api/tests/test_console_closeout_authz.py services/console-api/tests/test_r2_lifecycle_batches.py services/console-api/tests/test_r2_tenant_governance.py -q`

结果：63 passed，1既有Starlette warning，0失败；新增E文件18项在真实DB中覆盖显式无效/重复身份、开发缺省兼容、未分配/撤权/跨租户、授权内游标、USER拒绝与已写后409未知claim。首次E17项已绿，因为主agent共享main修复在runner启动前已生效，没有伪造红例。原始initial/final日志均保留。

生产2模块mypy通过，Ruff三个改动目标通过，py_compile检查新E用例UTF8/语法通过。未运行全仓、未启动服务、未提交推送。集中浏览器与组合验收由主agent处理。

## 保留边界

请求头仍只是开发/可信网关注入身份；重复/格式校验不等于验签。正式IdP/可信代理配置、真实MySQL竞争和组织生命周期仍未外部验收。当前有限批次不是跨服务事务；409保持UNKNOWN会要求人工只读核对，不能声称已回滚。

文件摘要：
- `services/console-api/src/console_api/auth.py` SHA256 `ffe69d9f315fe8d3e1d436211901c988773d00fac0502d2f42be0092d444aa35`
- `services/console-api/src/console_api/lifecycle_batches.py` SHA256 `8ce3ed59e40eceaf4d443da39428a15a650f87327f6a7ffd24e2ce85b73bfcb1`
- `services/console-api/tests/test_console_closeout_authz.py` SHA256 `dcdc0620fd2f16bf265939846ec517ee41ad1067f7d4b2138f6ead5ff17301ed`
- `services/console-api/tests/test_r2_lifecycle_batches.py` SHA256 `f617ab54aee93a6d830e70a3133f639ebef5a370b73bd059da6c8dbfed4a904a`
