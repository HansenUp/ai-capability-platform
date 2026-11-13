# R2质量链独立安全审查（A）

日期：2026-11-06。角色：契约作者A对D/E实现及主agent共享接线独立只读审查；未修改被审应用和测试。结论：本次检查未发现需要阻断本地合成集成的缺陷。该结论不替代主agent最终冻结候选、组合回归和真实环境验收。

## 实际审查范围

- `runtime/quality/common.py`、`regression.py`、`report.py`、`routes.py`。
- `runtime/api/quality_regressions.py`、`quality_reports.py`、`admin.py`与`main.py`接线。
- `runner.persist_run`的quality_source来源写入，正式`persist_run/drive`准入、取消与终态路径。
- `console_api/quality_gate.py`、`main.py`发布/灰度、`eval_gate.py`formal与历史Langfuse边界。
- Runtime迁移0019的表字段与唯一约束，现有定向测试对故障、取消、来源变化及管理披露的断言。

## 核验结果

1. **未知不重派**：启动先持久化父与预留child Run ID；唯一request键与用户/Agent范围锁控制首次启动，child由RESERVED条件写到STARTING。重复POST、GET、by-request均只观察。异常进入UNKNOWN；同主体同Agent的新request不能绕过活动/未知父记录。未发现读取触发重新调用模型的路径。
2. **取消边界**：每个child启动时父状态条件写与Run创建在同一事务；cancel更新父状态后只取消已经存在的Run。正常竞争中，cancel必须等待启动事务提交，从而不会将尚未提交的启动误判为永不存在。父状态不是EXECUTING时后续child不再启动；已有完成子项保留STOPPED_PARTIAL，不伪称全批无效果。底层取消仍有逻辑终态早于物理停止的既有限制。
3. **执行约束复用**：回归调用正式`runner.persist_run`与`runner.drive`，前者保留并发原子准入，后者保留版本验证、上下文预算、严格输出和取消检查。首批执行限制model-free/public/无工具及辅助上下文，不引入付费模型或高风险工具重放路径。
4. **证据绑定**：来源事件绑定config与完整不可变snapshot摘要；子Run校验tenant、subject、Agent/version、session父ID、初始消息hash、stored RunInput和quality child标记。连续事件/单个created/最终文本/固定数据集与规则摘要均参与重算，缺项不排除分母。配置或快照变化阻断；发布状态、灰度或eval引用变化不改变内容摘要，避免预发布放量使已验内容错误失效。
5. **发布不信布尔值**：formal模式走可信Runtime摘要；flag模式中的quality引用也强制核验。Runtime publish/rollout独立读取权威报告，不只信Console的eval_passed。Langfuse模式拒绝用有界quality报告替代原Langfuse门槛，生产启动原约束保留。
6. **授权与披露**：用户报告仅本人且当前Agent授权有效；管理摘要同租户require_admin，仅白名单投影，不返回owner、capture文本、case/来源/子Run ID。管理路由只在runtime_admin_enabled内挂载。服务端核验无法证明owner当前组/角色授权时失败关闭，不能伪造owner组声明。
7. **持久化与错误**：0019按0018顺序新增质量表，request和child唯一约束与模型一致；QualityRoute对正常、HTTP拒绝及422加no-store，422固定错误避免回显私有输入。

## 验证记录与边界

审查期间曾启动3文件定向pytest（regression/report/provenance）；收到主agent避免重复作者专项、统一集中回归安排后主动中断。命令退出2，输出为4 passed、1 warning及KeyboardInterrupt，**不作为完整通过证据**。本报告结论来自上述源码和既有用例断言审查；最终测试证据由主agent统一生成。

首批只证明私有数据集、public纯文本、model-free精确文本评分链；不能外推到共享数据集成员权限、通用DLP、业务语义评分、全部规范/红线审核、真实MySQL竞争、生产IdP或多节点恢复。未发现阻断缺陷不等于这些保留能力已经通过。

实现作者仍可能在本审查后修复细节；主agent需在最终候选摘要冻结时核对被审文件后续差异，新增安全语义变化应补审。
