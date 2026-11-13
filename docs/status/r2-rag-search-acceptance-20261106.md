# RAG向量、混合检索与重排统一验收（2026-11-06）

结论：本地合成向量、混合检索与规则重排已接入完整RAG主线，八角色三槽交付及统一验收完成；R2整体仍未完成。

按八角色三槽完成A持久向量、B检索管线、C可信质量、D知识页、EAgent/来源、F真实UI、G独立安全、H主线复核，父agent完成0021迁移、共享校验、质量UI、SDK及统一验收。分工见docs/design/r2-rag-search-eight-agent-plan-20261106.md，各角色报告r2-rag-search-a至h。

同一新合成TXT通过产品上传并生成持久数值向量，分别选择vector、hybrid、hybrid+rerank创建三个Agent；每种模式实际正式Run展示阶段和引用→显式固化来源元数据→冻结私有集→实际子Run回归→权威报告→发布重算→持久100%放量。向量模式用“质保时长”召回“保修期限”固定合成同义概念。均由真实UI完成，无API/DB代办业务。

最后同Agent无命中Run明确完成且空来源/空阶段；知识停用后旧Run内容拒读，三个质量报告均阻止再次放量。原keyword RAG上传到发布/撤权、纯文本双版本质量/回滚审计及独立工具0%审批亦在同新库复验通过。新三模式是一条复合test，另三个既有test合计4/4，不将三模式重复计为三个测试。

## 实现与边界

- 持久256维signed feature hashing，固定版本化合成概念词表，精确cosine扫描与0.05阈值/原始feature支持保护；不将哈希碰撞当相关。非预训练语义embedding、ANN或通用语义召回。
- BM25(k1=1.2,b=.75)与cosine各取最多8候选，RRF(k=60)融合；固定词元/概念/短语覆盖规则重排，最终top_k≤3。非神经cross-encoder，不据合成结果宣称真实业务准确率。
- v2来源固定search/vector_index_digest、参数描述与pipeline_digest、BM25/vector/fusion/rerank实际排序/分数；formal冻结和报告/发布整payload重算，不能只复制答案通过。质量仅source-hash-and-exact-answer，非faithfulness/recall或通用DLP评分。
- 旧keyword缺省四字段及v1payload保持；显式search:null或非法配置拒绝，不降级。旧0020文档迁移保留，向量缺失可owner显式补建，未知写锁按原文档只读校验/本人ACK，不覆盖坏索引。
- 当前签名human/租户/ACL及源/向量完整性在使用、发布和旧Run内容/持续流逐帧重验；G独立10项覆盖SQL向量+伪造digest、bool/NaN/model/lexicon损坏、ACL先于排名、实际Run读及坏向量发布拒绝。
- H发现query变化后晚到结果可能恢复旧来源，D已按query/mode/doc摘要签名及单调epoch修复，延迟/程序化变更负向契约通过，防ABA回到旧值。首轮真UI唯一失败为SPA导航后过早读URL；改等待目标产品页后核对，不放宽配置断言。回归状态helper改为等待当前读回DOM后判定，去除每模式无效20秒轮询，不改变业务。

范围仍dev/SQLite、签名合成身份、UTF8 TXT≤64KiB、单固定文档、model-free抽取问答。不含真实模型/预训练embedding、神经重排、PDF/OCR、生产连接器、分布式索引或生产部署。Console39仍16有界/23部分，181编号不变，R2整体未完成。未提交推送。

## 证据解释

真实UI：docs/evidence/r2-rag-search-20261106/mainline-ui-final.log、rag-search-mainline-ui.json及同目录旧主线JSON；页面替身权限/异常契约另见browser-regression.log，不当作业务全链。各模式search-stages/formal-sources/capture-metadata/quality-report/persisted-release截图为对应局部证据。H实际看图；UI样本只有一个候选，不能据截图声称改变了顺序；规则重排真实改序由B算法专项独立证明。

本批所有旧主线测试均显式把R2_MAINLINE_EVIDENCE/R2_RAG_EVIDENCE指向本批新目录，历史证据未再覆写。首轮failed的JSON与日志保留，second及新库final分别计证。最终固定源、构建/迁移、清理及数字见末节和acceptance.json。

## 最终集中结果

- 新库真实UI4/4；15文件页面权限/异常68/68，分别计证。三模式各distinct质量引用，来源/配置/阶段冻结并实际回归后持久100%放量。
- Console647通过；Runtime本批RAG/迁移/消息137通过、2环境跳过；API契约123通过。未重跑全Runtime，不沿用历史全量数字证明当前源码。
- 前端单元713通过；SDK Python及候选验证器90通过；12变更模块mypy与Ruff通过。
- 固定1302文件、46核心测试文件：662通过/2环境跳过/6已知警告；215第一方模块来自候选，工作区来源逃逸0。Runtime0021与Console0010迁移及init_db冷启动、SDK及Console/Portal类型构建全部通过，无skip-build。
- 相对上批冻结输入27修改/24新增/0删除，19历史桌面诊断保留排除；最终工作区与冻结源码摘要0差异。动态全局状态与本交付报告不入自指源码哈希。
- 两套自有fixture6端口关闭，合成令牌、数据库与启动缓存清理；浏览器contexts关闭，候选复现临时目录自动删除，归档保留/private/tmp/r2-rag-search-20261106-candidate.tar.gz。

机器汇总：docs/evidence/r2-rag-search-20261106/acceptance.json；九步映射：docs/status/r2-rag-search-map-20261106.json。没有本地有界代表场景的未解决主线阻断。真实预训练embedding/神经重排、生产索引和真实模型语义评估属于明确保留范围。
