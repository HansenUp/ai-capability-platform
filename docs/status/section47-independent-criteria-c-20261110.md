# 第47节C独立判据与合同审查

状态：17项独立阳性/阴性/unknown已冻结，原RAG05主例TXT、persona、query、23天事实不变。模型、服务、浏览器启动均为0。旧RAG05质量FAIL不升级、不重投。具体冻结字节见同名JSON及section47-c/criteria-initial-bytes.json。

同意新显式cited-claims-nli-v2/local-rag-faithfulness-evaluation-v2进入native0工程。旧V1保持；阈值entailment≥0.8、contradiction≤0.1、冲突阈值0.5、relevance≥0.35不变。8claims、每引用8premises、48唯一pairs、3cites、512原文字符的任何溢出均unknown，不截断选优。

允许的新增premise仅同chunk原连续标题和紧邻label:fact，必须可还原原codepoint区间/原换行/冒号/标点，不能合成主体、跨chunk或改写。query与claim均须匹配唯一标题主体/关系；多主体/歧义/同关系冲突、无引用支持或注入不可通过。即使数字完全一致也必须实际NLI满足原阈值。

证据必须完整记录claim、每引用全部eligible原span、原text/hash、适用理由与拒绝理由、pair唯一ID/原premise摘要/模型概率、literal guards/冲突、最后选中理由及预算。不能仅存best pair；缺pair、重复遗漏、非有限或非法概率、unknown均不能通过。模型原证据、系统派生span和最终质量结论分开。

C唯一文件：runtime独立policy测试、Console关键异常独立测试、390独立browser driver及本判据/evidence。实际SFC/Router+HTTP故障注入只算工程边界；父单lane实际写入/授权/模型与新报告才算真实产品范围。390需实际键盘操作、标签/焦点/忙锁/溢出核验，截图不能替代。权限撤销、CAS409、丢响应unknown、取消及质量拒绝须保守收口，不自动重发、放宽权限或替人工确认。

当前授权仅工程准备与合同评审；不由本文件启动native、服务、owner或Chrome。最终固定候选和原型映射仍父负责。


正式quality.metadata隐私合同补充：不复制语料/文件名/主体明文。使用原授权TXT+codepoint offset重建候选，并核text/raw/premise摘要；推理调用内部仍传精确原span。正式metadata保留全部候选ID/offset/hash、每pair概率/guard/冲突/选拒理由，不以隐去明文为由只存best pair。独立正例测试同时核原文本重建与实际fake infer输入一致，非只核自摘要。

已落实：Console actualSQLite/HTTP四项（撤权、CAS、丢响应unknown逻辑取消、取消旧action不可再保存）；Runtime政策独立阳阴性、阈值/非法概率/缺batch/预算/每引用/参考双向反例。均native0。390 actualSFC/Router driver已增加真实scoped CSS编译，键盘读取/unknown锁/显式逻辑取消、401/身份清理及质量拒绝本地出口；仅编译通过，实际Chrome待父统一执行，不能计UI已通过。


## 实际政策诊断与新组合证明边界

D01原13case真实诊断FAIL：主例完整标题+事实候选E0.78501041/C0.1983818，不降阈值；D02独立新revision2保留全部旧候选并追加原subject连续span，17case实际仍FAIL，主例新spanE0.428756/C0.55077986，原17结果/输入/锁/摘要保留。仅显式单句正例通过，不能称RAG产品准入。

D03作为全新cited-scoped-atomic-nli-v1/local-rag-scoped-atomic-evaluation-v1研究合同，冻结30输入/期望（旧17完整不变+13独立coverage/reference/跨chunk阴性）及4软件fault映射。只有唯一原标题主体、紧邻单字段事实及query/claim闭合语法的全字符语义coverage证明完整，才允许record绑定+原fact行→原predicate连续substring的NN阈值组合判据；不改写或拼句、无省略条件/否定/单位/关系。模式由结构预先确定，有标题但证明不全unknown且不可fallback。

原wholeclaim低分/矛盾完整保留为显式模型分歧审计，不按分数挑模式；它不等于新组合证明否决，也不等于wholeclaim NN已通过。此区别必须进入独立policy/schema/evaluation_scope/显式UI及新报告，不重解释原V1/V2/旧失败。真正source冲突仍拒绝，阈值不降，未知不得过。D03尚无模型执行准入；C不实施生产政策或调用模型。
