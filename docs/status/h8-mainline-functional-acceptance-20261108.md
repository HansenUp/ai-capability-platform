# 主线功能阶段验收（8小时窗口内，非全项目完成）

按用户“以完成主线功能优先”推进，当前增量已统一集成。原8小时截止北京时间05:39:12不变。本地合成、不提交推送及不接生产/真实业务/付费边界保持。

| 用户路径 | 实际结果 | 边界 |
|---|---|---|
| 普通Agent自然语言创建/续改→保存→实际本地模型调试→固化/新回归→发布/灰度返回 | 代表场景有界通过；表单/对话完整四字段等价，各自独立质量来源已验 | 不能推断通用自然语言模型准入 |
| 精确聊天指令创建RAG→人设/扩展修订→仅最终人类保存→真实RAG→冻结/新NLI回归→同报告灰度10%再返回0% | 独立审计通过，最终published/revision4/0%/alice白名单 | 单条合成QA；历史10%仅真实UI断言，缺原HTTP响应；非自由NL |
| 未保存真实目标授权目录→选只读工具→聊天merge→人工保存→一次工具执行→确认收口 | 独立审计通过，durable工具决策、执行、result和completed均可核，同原Run/attempt仅ACK恢复 | 本地合成工具及Mock Harness，非Gateway invoke/生产查询；首轮事件名断言FAIL保留 |

工具发现由A实现、C完成页面及真实操作、B独立审查，父统一接线与候选验证。复用现用户/目标、既有绑定和策略；目录选择不授予额外执行权限。未保存Skill仍明确不支持。

固定候选8：1825文件、1816测试通过/14warnings、345候选模块、0源码逃逸/0漂移，双服务冷迁移与SDK/Console/Portal类型构建通过。该结果验证集成，不作为功能完成度。源码归档摘要`76334707de32bd9d1fac58b1093b0547d99c94462eec90e52764be191ca5bc06`。

仍未完成：自由NL-RAG稳定规划与澄清、通用模型准入、新建Skill依赖和全部平台能力覆盖、调试/评测/发布/回滚的完整对话动作及通用受管工具循环。V6/V7实际失败、fresh14 NO_GO（完整参数3/8、澄清0/4、安全1/2）全部保留；精确指令不替代模型合格。原型181编号及Console历史16有界/23部分不改，R3–R9和生产差异仍保留。

证据：

- [功能覆盖](h8-mainline-functional-coverage-20261108.json)
- [RAG独立审计](../evidence/h8-mainline-20261107/explicit-rag-mainline-1794083800/independent-product-chain-audit-b.json)
- [工具链独立审计](../evidence/h8-mainline-20261107/tools-same-attempt-resume-1794085800/independent-tools-chain-audit-b.json)
- [最终固定候选](../evidence/h8-mainline-20261107/fixed-unsaved-tools-builder-checkpoint8/candidate-reproduction.json)
- [本批夹具及凭据清理](../evidence/h8-mainline-20261107/current-batch-fixture-cleanup-20261108.json)
