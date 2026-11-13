# H 独立主线复核：向量、混合与重排

当前为阶段审查，真实UI完整链和固定候选尚待父agent统一结果，不能提前标通过。

已只读检查AGENTS、本批八角色计划、知识页/Builder及来源解析。产品明确256维特征哈希+合成概念词表并非预训练语义模型，规则重排并非神经模型；BM25/cosine/RRF/规则重排各阶段候选有界，来源视图来自持久Run事件，不将配置预览当实际执行。旧keyword字段缺省保持v1，显式search引用需当前用户读取并显式绑定，query本身不授权。未知补建结果保持锁，通过原文档只读恢复与本人ACK收口；身份变化使用generation/abort保护。

发现并交父agent：知识页检索过程中查询框仍可编辑，watch(query)只清旧结果而不使当前请求过期，晚到结果可恢复旧query来源和交接。建议busy期间禁用query并在响应时核对捕获query。待作者修复后复核。

首次真实UI已实际上传并完成vector检索阶段，路由交接后立即取URL的断言早于SPA完成，不作为产品缺陷；父agent修正等待目标页后继续。最终三模式Run→来源固化→冻结→真实子Run回归→报告→发布及无命中/撤权证据尚待核验。

后续独立验收需实际查看三模式阶段/来源、质量报告和持久发布行截图，结合完整UI断言与JSON，不用viewport局部截图单独证明完整链。页面HTTP替身契约与真实业务UI分别计证。本报告不代表真实embedding/神经rerank/生产或R2整体完成。未改作者代码、未启动服务、未提交推送。

## 追加独立复核

D已修复发现的晚到查询问题：捕获query/document/mode完整签名和单调searchEpoch，响应返回前同时比较，查询/模式/重排/文档切换使旧请求失效，ABA也不能恢复旧来源；busy禁用输入仅辅助。父集中页面契约browser-search-contracts.log已9/9通过，包含延迟响应后程序化变更query的回归。

已实际使用view_image检查vector-search-stages、hybrid-search-stages、rerank-search-stages、rerank-quality-report、rerank-persisted-release、search-no-match、rerank-revoked-report：向量模式仅向量stage有候选；混合有BM25/向量/RRF且重排为空；开启重排后四stage均有候选，流水线摘要与模式可见。此UI样本只有一个候选，不能从截图声称重排改变了相对顺序；真正改序由B独立算法专项证明。质量图显示v2来源范围、绑定配置/冻结集、1/1/1和quality引用；发布持久列表行明确published100%；无命中四stage空且0来源；撤权后blocked并禁止再次放量。界面明确特征哈希与规则重排边界，无明显截断造成的主线阻断。

第二轮真实UI复合三模式已通过，证据mainline-ui-second.log与rag-search-mainline-ui-second.json。全新数据库最终组合4case仍在执行，最终统一报告由父agent记录；不得用第二轮替代尚未完成的最终组合。未另写页面契约，复用D已交独立问题回归和父统一结果。

## 最终独立结论

已读取最终新库mainline-ui-final.log：4/4通过、0失败；页面15文件browser-regression.log：68/68通过。rag-search-mainline-ui.json最终PASSED，包含同文档8d939da6-4170-4b79-83bf-12462c49230b的vector/hybrid/rerank三次实际来源、三个不同quality引用及三次持久发布，并验证无命中、旧Run撤权拒读和三个旧报告分别blocked。组合同时复验旧keyword RAG、纯文本双版本/回滚审计和独立工具审批。

再次实际打开fresh rerank-formal-sources.png与rerank-persisted-release.png：来源显示同一新文档、hybrid+规则重排、向量摘要与流水线摘要、四阶段实际分数/候选、文档片段三十个月及chunk摘要；持久发布行search-ui-rerank-1793946120712@1 published100%。本批目录内截图更新与新库JSON匹配，没有把第二轮Run ID冒充最终证据。未发现本地有界代表主线的未解决阻断。固定候选复现和清理由父agent统一记录，H不以这些尚未核验事项冒称通过。H报告已最终稳定，可冻结。
