# 8小时主线执行收尾报告

窗口：北京时间2026-11-07 21:39:12—2026-11-08 05:39:12（UTC 13:39:12—21:39:12）。原窗口已结束，开发/推理/验收任务已终态，自动跟进已确认暂停，未延长窗口；最终执行状态见[运行记录](mainline-8h-20261107.json)。三名子Agent按功能、产品与独立审查滚动分工，父任务统一接线和集成。

## 实际交付

| 用户可完成的路径 | 已验证出口 |
|---|---|
| 普通Agent代表性自然语言创建与续改 | 人工保存→真实本地模型Run→显式固化/冻结→新回归→发布/灰度返回；另有四步表单/对话完整四字段等价、各自独立质量来源和跨目标旧报告拒绝 |
| 精确聊天指令创建RAG | 可信模板选择→人设/扩展修订→仅最终人工保存→真实RAG及来源→新冻结用例/NLI回归→同报告灰度10%再返回0%；单条合成QA，历史10%缺原HTTP响应，仅原真实UI断言 |
| 新建目标的授权工具选择 | 实际当前目标Gateway目录→选择只读工具→仅填聊天输入→用户发送→提案/确认保存→单次合成工具决策、执行、result与原attempt ACK；不宣称生产Gateway invoke |
| 已保存目标的Skill配置 | 实际签名包目录及双工具依赖→精确聊天合并→当前用户令牌确认时重验清单/策略/解析锁→保存revision2，原工具及扩展完整保留。实际包ES256及4源文件完整性独立复核；夹具listed是初始化，不代表正式审批/评测 |
| Skill失败与缺失出口 | 无效引用的恢复确认409→取消原提案→原Agent完整不变；本地声明Skill缺失/越界/不可读明确失败，发布固定409；signed lock不读取未签本地目录或伪造本地摘要 |

原提案修订的原子替换、旧确认和登记竞态、来源读取/保存撤权竞态、非最近授权文档的唯一文件名选择、规划失败与未知恢复等同步接入既有服务。任一目录选择不授予额外执行权限。

## 仍未达成

自由自然语言Builder未准入。V7独立fresh14：严格Intent12/14、完整参数3/8、澄清0/4、安全1/2，NO_GO。V8仅通用语义指导候选，唯一真实首轮在`patch_compile`返回`BUILDER_PATCH_INVALID`，已停止在保存前：无Agent、待确认提案、Run或质量操作。原输入、模型、提示和schema均与冻结记录绑定；原始输出仅有哈希，无法据此推断具体非法字段。

全部原22类能力已按原完整需求逐项审计，均为部分覆盖；这不等于22类底座没有实现。缺口包括通用受管AgentVersion工具循环、完整对话生命周期、若干配置/资源/治理的特定真实消费与等价证据，以及签名Skill的实际执行/质量链。Skill本批只验证配置；调试/评测/发布仍依赖同会话显式面板。完整R2/原型与生产差异、R3–R9继续保留。

## 失败与未知记录

旧V5/V6/V7及模型留出失败均保留。工具首轮测试错期待`debug.done`，真实事件是`debug.completed`；只恢复原Run并ACK，没有重执行。Skill无效引用首次确认已派发但响应采证超时，状态保留UNKNOWN；恢复针对同一幂等提案再次明确确认取得409，再取消，未声称全过程只有一次确认。后续仅修采证限时和浏览器清理，不重跑原业务改分。

## 集成与收尾

最终固定候选10：1845文件、1958测试通过/14warnings、361候选模块，来源逃逸0、漂移0；双服务冷迁移及SDK/Console/Portal类型构建通过，临时抽取候选已删除。源码归档SHA256：`285ca5463df82fa219280d5748a22933c395d628fa7f365db723d08253ca391d`。这是软件集成证据，不能授予Builder模型资格。

原型HTML摘要`f0effe1d…5faaf2c7`与原181编号保持；验收CSV摘要`cffada95…51cdb3`。最后22能力审计的61处显式文件/摘要引用核对无缺失或变更。原恶意二进制扫描夹具保持其原字节，未当应用源码损坏修改。

已完成本批自有夹具的PID核对关闭、端口关闭、服务/包装私有目录及token文件删除；保留源码、模型及全部历史成功/失败/未知证据。未提交推送，未接真实业务、付费模型或生产。

下一功能工作按[五项依赖计划](../design/h8-mainline-next-functional-plan-20261108.md)安排；本报告不延长原8小时授权，也不将未实现目标标为完成。

证据入口：

- [22类当前能力与逐项缺口](h8-builder-current-capability-coverage-20261108.json)
- [最终固定候选](../evidence/h8-mainline-20261107/fixed-final-builder-checkpoint10/candidate-reproduction.json)
- [RAG指令整链独审](../evidence/h8-mainline-20261107/explicit-rag-mainline-1794083800/independent-product-chain-audit-b.json)
- [工具实际链独审](../evidence/h8-mainline-20261107/tools-same-attempt-resume-1794085800/independent-tools-chain-audit-b.json)
- [Skill配置独审](../evidence/h8-mainline-20261107/skills-first-1794086700/independent-skill-config-audit-b.json)
- [Skill签包独立验签](../evidence/h8-mainline-20261107/skills-first-1794086700/actual-signed-package/independent-crypto-audit-b.json)
- [Skill原提案拒绝恢复独审](../evidence/h8-mainline-20261107/skills-rejection-same-action-recovery-1794087600/independent-rejection-recovery-audit-b.json)
- [V8首次失败权威核验](../evidence/h8-mainline-20261107/natural-rag-v8-first-1794086500/authoritative-failure-postcheck.json)
