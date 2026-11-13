# C：草稿未知写结果恢复合同与共享校验

日期：2026-11-07。状态：共享合同与作者定向验证通过；两处产品接线、页面和固定候选由D/父完成，本文不将其标作已验。

## 真实阻断

- AgentBuilder.vue保存响应丢失后设置uncertain；reconcile()只检查目标存在，不比较内容且永不解除uncertain；reloadSaved又拒绝uncertain。用户只能整页离开并重新打开，原页没有可核验的明确结束出口。
- AgentLifecycle.vue的mutationObserved已比较完整system_prompt/model_alias/harness/config，但closeObservedMutation仅更新draftBaseline而不采用读回revision。若原保存成功但响应丢失，ACK后下一次保存仍使用旧revision而409。
- Lifecycle对POST /agents的409沿用跨服务发布未知语义；该草稿入口本地事务409没有成功保存，宜单独确定拒绝并保留编辑，不能据此改变publish/canary/rollback的未知处理。

GET /agents已提供当前授权草稿内容与服务端revision，可复用，不新增后端接口、迁移或第二套写回执状态机。

## 共享接口

新增apps/console-web/src/draft-save-recovery.ts：

- freezeDraftSaveIntent(scope, body)冻结提交时的用户/角色/租户及完整JSON payload，深拷贝/深冻结防后续编辑改写意向。可选undefined的expected_revision按真实JSON请求省略。
- reconcileDraftSave(intent, currentScope, rows)只读验证，返回matched（revision、不可变snapshot）、mismatch（原因及字段名）、unavailable（原因）。比较完整system_prompt/model_alias/harness/config，JSON对象键序不影响结果，数组顺序/缺省与null保留语义。
- 原请求必须有安全整数expected_revision≥0；读回必须为唯一相同目标的draft、安全整数revision≥1且不小于原基线。0=create-only可匹配首次真实版本；同内容no-op可不递增revision，更晚同内容可采用真实当前revision。
- 当前工作身份必须与原请求一致；响应若携带tenant必须一致。缺失/重复目标、非法列表/内容/基线、已发布、内容差异或身份变化均不能返回matched。字段差异只给字段名，不复制敏感值。

本合同只能证明当前授权可见的草稿与原保存意向一致，并提供新的CAS读取基线；不能证明原操作执行了一次，不能证明缺失目标意味着原写入未发生，不能自动重投。省略expected_revision的旧请求保持锁定，不因内容相同推断安全恢复。

## D/父接线注意

1. 未知结果必须持有原意向，不能用当前编辑目标或后续表单内容替换；对账针对原agent/version及scope。
2. 首次matched仅展示可核验候选。用户显式ACK前再次GET并调用共享校验；身份、目标、当前内容/状态变化后使旧候选失效。
3. 匹配snapshot深冻结，与GET响应对象独立。ACK采用其revision与原目标作为后续CAS基线，清理旧未知意向，但不自动发POST。
4. 若用户在原保存后继续编辑，保留当前编辑，并用原提交快照而非当前表单建立已保存基线，正确标dirty。不得将未提交的当前编辑一并标已保存。若保留复杂表单基线成本高，可显式告知后只读重新加载已核验快照，但不能静默丢编辑。
5. 切换或修改目标后仍允许对原意向只读核对；后续新目标仍create-only，不能借恢复赋予另一个目标旧revision。
6. 409仅对本地草稿保存可确定拒绝，跨服务生命周期操作仍按原安全锁及对账。

## 定向验证

node --test apps/console-web/tests/draft-save-recovery.test.mjs：13 passed，0 failed，246.8ms。覆盖意向不可变、全字段差异、JSON键序、create/noop/更晚revision、旧/非法基线、缺失重复目标、跨身份/租户、发布/坏结构及返回快照隔离。首轮optional undefined被canonical拒绝（12通过1失败），修为实际JSON省略语义后全13通过，未放宽匹配合同。

apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json：通过。

git diff --check（新增两个文件）：通过。日志/tmp/r2-continuation-c-unit.log与/tmp/r2-continuation-c-types.log可供父归档。

未起服务、未改生产后端/共享入口/全局状态，不提交推送。两入口真实UI、原未知锁安全分支、后续编辑成功与最终候选复现由父统一验收。
