# 远端模型及语义合同有界验收

三路执行：A语义extract V1/V2与原文/配置目标路径绑定，B远端provider及当前资源严格预览，C独立新判据。父交付可执行诊断消费者并集中验证。服务调用层已可使用；新的自然语言建Agent完整产品链仍未通过，未更新为完成。

- 三个服务真实合成调用成功：27B生成、4096维Embedding、Reranker。密钥仅在子进程环境中使用，未持久化。配置及运行见[说明](../models/external-validation-20261110.md)。
- 首向量适配因返回模型路径与请求别名不同严格失败；已保留首FAIL，显式绑定服务声明的精确响应标识后适配器三端通过。该标识不是权重revision。
- 首公开工程V1语义调用失败，原文引用和值不等、配置引用多转义、执行器字段误放。未修答案或重跑原例。
- 新独立S04 V2唯一实际调用：四字段完整原值及literal引用均正确，但模型把model_alias/harness/config角色判为data；服务端正确要求澄清，candidate为空，独立判据FAIL。首安全审批拒绝时网络调用0；本地完整来源核查与独立作者合成审计后，相同动作获准实际执行1次。未变更输入、目的地或判据以绕过审批。
- 最终100项定向组合通过、1项既有Starlette弃用warning；Ruff及7份新生产/脚本源码UTF8、NUL、AST检查通过。旧96项为observer扩展前口径，不能累加。另C公开独审Provider11/语义13项为纯合同/Mock，不是额外真实产品验收。

证据：`docs/evidence/remote-validation-20261110/combined-observer-targeted.log`、`final-source-receipt.json`；独立S04结论 `docs/evidence/core-semantic-c-20261110/semantic-only-s04/independent-original-final-safe.json`。CLI禁用验证确认为0请求并持久化安全失败receipt。所有新自有工件凭据前缀扫描通过，没有启动本地服务，没有提交推送。

剩余主线：实际产品中的澄清/人工意图确认、新semantic witness、完整当前来源与资源CAS仍无消费者；预览始终不能直接保存，不能降级为legacy手动提案来规避来源保护。新3个UI判据未消费，下一切片先接这一真实产品出口，再同对象保存→既有锁定本地Run→显式固化/冻结→新回归→匹配合格报告→人工10%到0%。远端目标Run/独立RAG索引需另有真实模型版本绑定，不能冒旧锁定本地模型或借旧报告。

原8小时自动化保持PAUSED，无新窗口或后台任务；旧失败、完整原文与质量门槛保持。实时状态见 `docs/status/semantic-remote-mainline-20261110.json`。
