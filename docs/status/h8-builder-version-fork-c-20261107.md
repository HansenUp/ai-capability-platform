# Builder 已发布版本续建：C API增量

新增builder_version_fork.py三条signed-human接口，当前ADMIN、原session所有权和Agent assignment逐次验证。source给出完整system_prompt/model_alias/harness/config权威摘要；灰度revision不进入摘要。POST同tenant/user/sourceSession/UUID派生确定新session，事务内调用既有create_proposal生成待人类确认的完整复制提案，不写Agent、不发布。GET原UUID恢复真实session/action；同nonce变更目标version或摘要409，不把既有动作称无效果。

source_not_published/source_changed/target_exists三种创建前409明确detail.no_effect=true；其余不泛化。相同nonce重复只读回原提案；当前权限撤销后恢复同样拒绝。仍由既有人类确认/资源校验保存，保存后原published不变。

新专项13例与既有Builder sessions14例共27pass（2.16秒，1依赖弃用warning），Ruff和git diff --check通过。覆盖原子提案、重复/GET、真实确认新草稿、旧发布快照完整保留、灰度变更摘要稳定、意图冲突、三类前置无写、actor/tenant/role/token、当前assignment撤销及proposal flush后注入失败无孤儿。测试身份源为合成替身，不称真实签名服务或浏览器整链；父负责接router、新fixture和B页面真实链。

同期CAS：PublishIn/CanaryIn支持省略兼容的strict正整数expected_revision；显式null/bool/非正/string/float拒绝422。两入口锁读后先比较，过期409在任何Runtime/质量调用前。17新例+旧并发CAS4例21pass（1.56秒），父接前端revision并负责组合验收。
