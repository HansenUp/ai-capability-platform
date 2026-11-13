# C：Agent变更前后值审计补齐

2026-11-06；对应console.audit-ops.02。仅当前本地合成Console开发测试；无迁移、真实业务、付费模型、生产或提交推送。读取了AGENTS、最新PROJECT_STATUS、project-state、implementation-plan及V1.2 Console操作审计原型；不承诺原型一年留存SLA。

## 范围与行为

现有create/save、publish、offline及visibility已经记录安全before/after，本批不将它们计作新增。新增三类真实Console事务内前后投影：

- `agent.canary`保留原from/to/eval_*，增加版本、状态、模型别名、Harness、配置摘要、灰度比例、白名单去重计数及摘要。白名单身份不加入新快照；不会存入提示词、完整config或JWT正文。
- `agent.rollback`保留原retired，增加目标以及所有本次受影响版本的前后状态。已退役目标重新激活时亦纳入。明细最多100条；总数、截断标记和覆盖全部受影响版本的摘要保留，不能将截断误当全部。
- `agent.assignment`保留原users，增加当前真实归属集合before与新集合after；主体标识与原有users相同权限范围。持有Agent行锁后读取旧集合，与替换和审计同事务提交。

canary/rollback沿既有版本锁增加明确行锁读取；先取得前态，再执行Runtime调用，只有Console本地提交才出现本地变更审计。Runtime失败无成功审计。这里不是跨服务原子事务：远端成功、本地提交失败仍可能不一致，不从没有Console审计反推Runtime未执行。配置摘要使用既有不可变配置摘要规则。`_audit`服务器资源标记与当前管理归属过滤未变，包含@的标识仍精确匹配，不按展示前缀授权。

## 文件边界

- `services/console-api/src/console_api/audit_snapshots.py`：最小发布状态、受影响版本有界投影。
- `services/console-api/src/console_api/main.py`：仅导入及canary/rollback/assignment局部。
- `services/console-api/tests/test_r2_local_audit_snapshots.py`：7条新增持久化/隐私/权限/失败与截断负例。
- `services/console-api/tests/test_s10_assignments.py`：原有精确detail断言补before/after；保留users/_resource与全部拒绝、重启和撤权断言。

## 验证

`c-audit-tests.log`：本批7＋既有assignment/H权限/Console生命周期组合，共26通过、0失败、1既有Starlette弃用warning。含实际TestClient→正常Console持久化→audit/search/detail读取：灰度前后、提示词/config/JWT/ACL私密文本不进入新摘要、双向回滚含退役目标、Runtime409无本地成功审计、当前撤权后详情404、跨租户及@前缀对象不泄漏、草稿拒绝无审计、超过100版本时被省略版本仍影响全量摘要。

目标Ruff通过，main/helper两模块mypy通过，日志同目录`docs/evidence/r2-local-gaps-20261106/c-audit-{ruff,mypy}.log`。未自行运行全仓或启动服务，集中浏览器/最终集成由主agent执行。首轮新测试2处错误假设旧`/audit`摘要含id，改为真实`/audit/search`详情id契约；未修改产品返回或放宽安全断言。最终26/26通过。

## 保留差异

旧历史记录不补造前后值。`agent.bindings`的旧detail是任意node_group→weight，合法组名可为before/after；原地增加同名键会破坏兼容，因此经主agent确认本批保留，待独立版本化审计协议处理。Node/Skill其他历史动作亦未扩展。不能因此把audit-ops.02全部原型要求或Console23项/R2整体标完成。新审计为Console控制面观测，不等于Runtime因果提交证明或生产永久不可篡改存储。
