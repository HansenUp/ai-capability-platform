# G 独立安全审查与跨链反例（2026-11-06）

范围：真实隔离草稿、权威来源质量与服务端报告之间的入口边界。业务代码只读，仅新增test_r2_isolated_quality_security.py，未委派、提交或启动独立服务。

## 实际发现

1. **Worker重投可错用同名正式快照。** 真实隔离Run完成后模拟执行中断的working状态，存在同名published版本时，直接队列消费入口drive_durable仍调普通driver，使用DIFFERENT FORMAL SNAPSHOT。正常isolated marker与marker被改但DebugAttempt仍反向绑定两种反例均失败。原日志g-security-initial.log为2失败/2通过。父已加入权威marker及反向attempt绑定检查；原反例修后通过，另覆盖quality:与isolated-evaluation通道不重新派发。
2. **管理报告未拒绝子Run的非公开/隐藏模型输出。** 真实工具执行→显式固化冻结→实际回归初始报告可发布，随后将子Run末轮model.response标taint/confidential分类，管理report.build仍可发布。g-source-security-initial.log保留2失败/1通过。F已补全事件分类/taint与reasoning/thinking拒绝，原反例及两条隐藏输出反例修后通过。未改阈值或样本。
3. **旧草稿回执入口可能泄露撤权后的真实输出。** 真实隔离执行持久结果后撤Agent ACL，普通Run读取会拒绝，但GET draft-debug/attempts/{id}仍200返回原text。原日志g-draft-read-initial.log为1失败。测试同时检查/events、ledger、reconcile/acknowledge回执，要求拒绝或不含内容的恢复投影，避免锁恢复被阻断同时泄露旧内容。此项由父补统一private_view：撤权后仅投影无内容的锁/Run元信息，文本和事件不可读；所有12项原样复测通过。

## 验证状态

- 初次修后11项（除撤权草稿回执读取）通过，g-security-fixed-except-read.log为历史检查点。最终12/12通过，5.61秒、1条既有Starlette弃用warning，见g-security-final.log；Ruff通过。
- Worker原样反例与签名HTTP resume/同租户其他用户及平台管理员读取私有Run均按预期拒绝。
- 服务侧报告不推断历史角色/组；仅显式owner授权恢复时可重新通过，原操作实际重新核验。
- 第3项已原样重跑完整12项；三组初始失败日志保留，不删除原反例，不放宽断言或质量阈值。

明确边界：本地只读合成工具和TXT、无业务外部效果；数据库修改用于故障/篡改注入，非真实UI验收步骤。旧草稿Mock及正式流量独立。没有将只读trace spy叫业务工具实际执行或通用生产安全保证。

## 最终独立复核

父修复后G复读private_view及所有调用点：GET ledger/inspect、execute/reconcile/acknowledge均经统一real当前来源检查，失权仅允许无内容的恢复元数据；events/stream拒绝初始失权，流内逐帧重验并在失权时收口；旧/case拒绝local_real转正式质量入口。测试实际验证撤权后的receipt/events/ledger与POST恢复回执不再泄露原输出。SSE逐帧为代码复核范围，未另冒称真实浏览器流中撤权测试。

F额外加入原capture来源的完整事件/source_digest重验，G已复读新source_contracts.original_source；该额外保护未新增G反例测试，不能计入12项独立数。G只修改专属测试与报告，未修改业务文件；所有文件已停止编辑，可纳固定候选。
