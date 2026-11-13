# 本地预训练Embedding与神经重排统一验收（2026-11-06）

结论：真实本地预训练Embedding和神经重排已接入完整RAG主线，八角色三槽实施及统一集成验收完成；R2整体仍未完成。

按八角色三槽完成A公开模型选择/下载/适配、B神经索引检索、C可信质量、D知识页、EAgent及来源、F真实UI、G独立安全和H主线独审；父agent负责0022、共享发布/执行校验、依赖/SDK/质量UI、候选及清理。具体分工见docs/design/r2-rag-neural-eight-agent-plan-20261106.md，各角色报告r2-rag-neural-a至h。

## 实际模型与运行

下载两个官方Apache-2.0多语种模型到.local/rag-models，锁docs/models/rag-neural-models.json固定revision/逐文件size和SHA。Embedding为sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2(e8f8c211226b894fcb81acc59f3b34ba3efd5f42)，384维、attention-mask mean pooling+L2、128token；重排为cross-encoder/mmarco-mMiniLMv2-L12-H384-v1(1427fd652930e4ba29e8149678df786c240d8825)，512token，实际query/passage CrossEncoder rawlogit降序。两者ARM64 qint8 ONNX，CPU单线程，精确ORT/tokenizers/numpy版本锁定。模型artifact共263,205,499字节，保留以便复测，不随临时数据库清理、不入源码归档。

A实际冷推理证明中文保修问句相关余弦高于天气文档、实际crossencoder相关分数高于无关；不是手写概念词表替代。推理无网络/自动下载、remote code或付费模型调用；只有显式prepare --download准备公开文件。每次调用先重验当前文件与运行库版本，允许root/manifest/text键的确定性缓存；cache不豁免模型完整性，不声称每次回归物理重新推理。实际模型smoke清cache后ORT.run，实际Run/子Run通过同真实模型接口。

## 主线与边界

同份合成TXT在产品读取模型可用性→owner显式建预训练索引→分别vector/hybrid/hybrid+神经rerank固定模型/索引挂载→正式Run展示实际阶段/模型manifest/摘录来源→显式固化冻结→真实子Run→v3质量报告→发布重算→持久100%放量。首轮真UI复合1/1通过，无API/DB代办业务。新模型配置显式search.neural双摘要，旧v1关键词/v2特征哈希与规则模式不自动升级。

神经索引最多16chunks，原TXT和分段范围保持；Embedding128token及CrossEncoder512token明确right-longest-first截断，不宣称整个512字符片段都已编码。回答仍证据摘录，没有接生成式LLM。余弦阈值0.3为固定本地政策；模型可用不等于通用召回正确，报告仅来源/模型/stage哈希与精确摘录答案，不是faithfulness、recall或真实业务语义质量评分。rawlogit可正可负，不是概率。UI单候选图不证明改变排序；相关/不相关pair由实际后端模型专项验证。

C初次真实模型专项复制旧规则场景的大量重复无关filler且问句混合保修/配送，向量低于阈值导致3失败；保留日志。改为短自然合成保修文档及单主题语义问句，产品阈值未降低，实际模型+质量14/14无skip。该事实限制样例泛化，不能用成功场景声称真实业务准确率。另首次未启显式neural profile被拒也保留，不当产品成功。

G发现malformed源模型锁字段缺失可导致500，父agent已统一锁结构/参数/路径/manifest校验为受控unavailable；独立11实际模型安全项通过，覆盖热cache后缺模型、ONNX/tokenizer/config同大小篡改、依赖版本漂移、模型root变化、坏索引/发布、旧Run/持续流重新验证。保留原模型未改，故障只用临时副本且已清理。模型缺失或异常不回退合成。

范围仍本地dev/SQLite、签名合成用户、合成TXT与CPU公开模型；非ANN/生产索引平台、PDF/OCR/生产连接器，不接真实业务/生产部署/付费推理，未提交推送。Console39仍16有界/23部分、181编号不变，R2整体未完成。

## 证据

docs/evidence/r2-rag-neural-20261106内model-actual-smoke.json、model-download.log、models-a-final.log、b-pipeline-actual.log、quality-models-actual-final.log、security-g-final-clean.log分别证明模型下载/实推理及后端专项；实际UI见mainline-ui-initial.log和rag-neural-mainline-ui-initial.json。页面HTTP替身权限契约与真实UI业务分开计证。最终NN截图使用neural-前缀，旧模式兼容截图仍vector-/hybrid-/rerank-，避免同批覆盖；历史目录全部独立保留。

H已实际看模型索引/manifest、stage、质量及持久发布/无命中/撤权图；截图仅证明对应局部，全链由UI断言/JSON及持久读回共同证明。最终新库组合、固定源码与模型锁复现、清理汇总见末节和acceptance.json。

图像命名说明：H报告记录的是首轮当时未加前缀的NN截图名称。最终组合将NN截图统一加neural-前缀，vector-/hybrid-/rerank-旧名用于旧模式兼容；核对最终预训练模型请使用neural-前缀。父agent已实际查看最终neural-rerank-formal-sources与neural-rerank-persisted-release，模型manifest、实际神经score和同Agent published100%一致。首轮JSON另存initial，不以旧兼容图冒称NN证据。

## 最终集中验收

- 全新数据库真实UI5/5；16文件页面权限/异常71/71，分别计证。NN三模式与旧合成三模式各自取得报告放量，旧关键词/纯文本/审批兼容。
- Console647、Runtime本批168通过/2环境跳过、API125、前端单元718、SDK/校验器90通过；15模块mypy及Ruff通过。未重跑全Runtime，不冒用历史全量结果。
- 固定1326文件、50核心文件：693通过/2环境跳过/6已知警告，222第一方模块来自候选，工作区来源逃逸0。模型实际测试strict REQUIRE_MODELS=1，不把缺权重skip当通过；外部只读权重由冻结lock逐项验。Runtime0022/Console0010迁移及init_db冷启动、SDK与双端类型/构建通过，无skip-build。
- 相对前批32修改/24新增/0删除，19历史桌面诊断保持排除；源码最终0漂移，权重逐文件SHA最终一致，总263,205,499字节保留本地。
- 两套自有fixture共6端口关闭，合成令牌/数据库/启动缓存、G故障副本及候选复现临时目录清理；模型和/private/tmp/r2-rag-neural-20261106-candidate.tar.gz保留供复测，未提交推送。

最终汇总：docs/evidence/r2-rag-neural-20261106/acceptance.json；模型复测锁与路径：model-installation-final.json；九步映射：docs/status/r2-rag-neural-map-20261106.json。没有本地代表场景的未解决主线阻断，不将该结论泛化为一般语义质量、生产知识平台或生成式LLM能力。
