# H：本地预训练RAG独立产品与主线复核

本报告定稿：源级独立复核、首轮真实UI1/1复合三模式与8张实际图像核验通过，未发现本地有界代表主线的未解决产品阻断。全新数据库五case及固定候选由父agent集中记录，本报告不预报尚在执行的结果。未改作者产品代码、未启动服务或子agent，未提交推送。

## 已只读核对

- 下载与模型锁明确区分官方预训练多语MiniLM和前批合成特征哈希。Embedding为384维、attention-mask mean pooling/L2、128 token截断；Cross-Encoder512 token截断，CPU单线程ONNX，raw logit允许负或零而非概率。512字符chunk不等于全部进入模型。
- 知识页有当前用户应用身份、模型可用性读取、显式构建预训练索引、synthetic/pretrained来源选择，不能在缺模型时偷偷降级。模型参数投影没有本机路径或令牌。预训练索引1–16片段限制明确。
- Builder只把query视作提示，当前终端human与Console身份须匹配，重新读取原文档并核对neural index及两模型manifest摘要，再显式绑定/保存。旧keyword/特征哈希/规则模式不自动变为预训练模式。
- Run来源显示持久v3模型清单、检索模式、模型与管线摘要及各阶段；v3神经rerank保留有限负logit。回答明确仍是来源摘录，未接生成式LLM；不将检索或精确答案验证冒称语义质量评分。
- 知识页provider/query/mode/doc变化有searchEpoch及请求签名，身份变化有generation/abort；不能由晚到旧结果恢复当前交接资格。Builder绑定操作亦捕获当前选择签名。
- 神经build未知结果保留原scope/document/source及两模型摘要，按原文档读回并显式validate同引用后才可本人ACK；404/模型不符不能解锁，身份变化不清未知锁。

暂未发现新的产品主线阻断。低优先级表述建议：知识页检索调试首句统一“256维数值向量/规则重排”可改为按synthetic/pretrained区分，后文已清晰说明真实模型，未据此把预训练模型当合成。

## 证据边界

A真实模型10项/B实际管线41项属于模型与后端专项，不能单独证明用户UI闭环。C初始复用大量合成filler和多主题query的样本未达到向量阈值，父agent改短自然保修资料/单主题语义query而未降低产品阈值；只证明代表场景，不能外推一般中文检索准确率。

最终仍须结合实际ONNX来源Run、显式固化冻结、真实子Run回归、权威报告和持久发布行；实际看图应覆盖模型manifest、神经阶段/来源、v3质量scope及published100%。页面HTTP替身契约与真实业务UI分别计证；权重与模型锁须保留本地，并由冻结源码使用显式模型根验证，不把外部工作区源码当候选来源。

## 首轮真实UI与实际图像复核

已核对mainline-ui-initial.log：1/1复合三模式真实UI通过，无失败或跳过；rag-neural-mainline-ui.json完整记录上传、模型可用、显式构建预训练索引、三模式检索/Agent挂载/正式Run来源及各自质量发布、无命中、停用、旧Run拒读及三份报告阻断，最终PASSED。三份quality引用不同，不能把一份报告重复当三个模式通过。

H实际打开8张图：pretrained-index、rerank-formal-sources、rerank-quality-report、rerank-persisted-release、vector-search-stages、hybrid-search-stages、neural-no-match、rerank-revoked-report。

- 预训练索引图可见神经索引摘要、两模型manifest以及官方model_id/revision，Embedding384维/128token、mean/L2、CPU qint8及Cross-Encoder512token；同文档旧256维合成索引并存，但预训练绑定使用独立神经索引，未冒充旧哈希向量。
- 向量图只有真实向量stage非空；混合图有BM25、向量及RRF；神经重排图四阶段非空，重排logit为8.9647541，与前阶段分数分开展示，并明确非概率。该图分数为正，负logit合法性由G与后端专项证明，不能从本图声称观察到负值。
- 神经来源图显示持久文档/版本/神经索引、流水线摘要、实际模型完整manifest及保修“三十个月”片段；未使用生成式模型的说明清楚。此UI样本最终只有一个候选，不能据图证明重排改变候选先后或一般检索准确率。
- 报告图可见同Agent/冻结集修订2、配置/数据集/快照摘要、v3精确摘录质量scope、1/1/1与quality引用；持久发布行是同Agent@1 published100%，比只看表单100更有证据。
- 无命中图四stage与来源均空；撤权图当前重算blocked且发布/灰度按钮禁用。旧Run拒读及三个报告全部拒绝由UI断言/JSON联合证明，单个局部截图不能替代整条链。

首轮未发现本地有界代表主线的未解决产品阻断。最终全新数据库五case组合及固定候选由父agent统一验收报告记录；本报告已稳定停止修改，不以首轮通过冒充最终新库结果。
