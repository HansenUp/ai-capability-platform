# D：双草稿入口未知保存的页内恢复

日期：2026-11-07。状态：实现与类型/语法验证通过；真实浏览器由父集中执行，本文不宣称其已通过。

## 实现

AgentBuilder.vue在发起保存前冻结原提交scope、完整payload及提交时UI状态（包括能力、选项、挂载），保存响应未知后保留该意向。只读核对使用C的reconcileDraftSave完整匹配，显示matched/mismatch/unavailable；差异仅显示字段名。只有matched显示显式“确认采用已核对草稿并继续编辑”按钮，点击后再次GET核对，不能使用旧匹配结果解除锁。

确认时采用读回真实revision与原目标作为CAS基线。基线来自原提交时UI，规范化已保存config；后续用户对名称、提示词、能力或高级配置的修改仍保留且标dirty，不静默当作已保存。挂载保存与普通保存同样冻结完整意向。目标变化不改写原意向，之后新目标仍create-only。读取失败/撤权/目标缺失/内容差异/无CAS旧请求仍保留写锁，没有自动重发POST，也不把读回匹配声明为exactly-once。

AgentLifecycle.vue同样冻结草稿意向。通用只读核对对草稿使用完整合同，显式ACK前再次GET验证，再采用revision及原提交baseline，修复ACK后继续保存仍用旧revision的问题。仅POST /agents的409明确视作事务拒绝，保留编辑且不进入未知写锁；publish/canary/rollback等跨服务409仍保持原未知语义。

## 定向验证与交父材料

- 两视图vue-tsc --noEmit通过；日志/tmp/r2-continuation-d-types.log。
- 新browser/r2-mainline-continuation-draft-recovery.test.mjs语法检查通过。
- git diff --check通过。

新浏览器脚本包括两条真实故障注入链：Playwright仅截住用户实际发起的保存请求，通过route.fetch使Console真实提交后abort响应，再用产品只读核对/显式ACK及第二次保存；断言仅两次不同保存、第二次expected_revision=1。Builder额外验证原请求之后的编辑保留dirty；高级入口验证ACK后无CAS冲突。第三条是HTTP替身的撤权拒绝契约，独立于真实后端验收。

尚未自行启动服务/执行浏览器；父负责集中实际运行、既有主线及独立ACK竞态检查。独占变更：两个view、新browser专项、本报告；未改共享helper、后端、全局状态或迁移，未提交推送。
