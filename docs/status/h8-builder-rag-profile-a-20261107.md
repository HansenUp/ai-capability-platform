# Builder 同会话 RAG 模板：Runtime 增量

新增 `runtime.api.builder_rag_profiles.router`（父负责main接线）和
`runtime.execution.builder_rag_profile`，复用现有合成TXT、当前ACL、原RAG配置与模型锁。
只提供目录及待确认配置模板，不创建文档/索引、不保存Agent、不执行用户检索或生成、不修改授权。
不扩完整R3；不把Builder 7B/14B规划模型替换为RAG执行生成模型。

接口：

- `GET /v1/builder/rag/documents?limit=1..5`：`builder-rag-documents-v1`，当前有权且完整性通过的indexed metadata，`complete=false`。
- `POST /v1/builder/rag/profiles`：只读factory，输入固定docid/version/sha和显式`keyword|neural_generation`，返回`builder-rag-profile-v1`完整配置模板。

目录/模板只返回白名单元数据，无content/text、ACL成员、owner或机器路径。
神经元信息损坏不伪称indexed；目录只计`unavailable_count`，不列出损坏源标识。
两个接口均当前签名terminal human、dev、SQLite、显式synthetic RAG环境，响应与401/404/409/422/503保持no-store。
每次按当前tenant/subject/groups/roles重新查ACL；源版本/基础索引摘要重验，慢模型检查后再次验ACL和固定pin。

`keyword`模板只包含原document pin/top_k3，不触碰生成或神经模型。
`neural_generation`必须已有真实神经索引，强制hybrid+neural rerank；复用
`neural_index.verify_index`核验实际Embedding/重排及索引，当前生成/NLI
`model_catalog.available`、`generation.validate_reference`及`faithfulness.policy`固定模型与政策摘要。
缺索引/模型/评测显式503，引导原有显式索引流程；不自动建索引或降级keyword。
模型/索引核验有60秒等待上限，不启动生成答案。

模板均`model_alias=default-chat,harness=mock,data_class=public,tools=[]`，沿原RAG受管生命周期；
真实本地生成由`synthetic_rag.generation`的旧0.5B摘要显式绑定。
`selection_is_authorization=false`和证据`context_is_authorization=false`：观察不授保存/执行许可，
原save/preflight/Run授权、固定引用及正式质量流程继续权威重验。
前端/Console需保留opaque扩展，遇到tools/独立生成等模式冲突显式处理，不能默删或internal降public。

专项17项通过（1条既有Starlette弃用warning）、Ruff F/E9通过。真实签名上传/目录/跨租户/他人/撤权/
固定pin/基础index篡改/机器filename/损坏神经metadata/limit5/no-store均实际测试。
神经成功与模型缺失用mock仅验合同及fail-closed，不是实际模型或Run通过证据。
实际原模型/神经indexed文档及同会话保存Run由父统一启动新fixture后验收，本报告不提前宣称通过。

B交叉审发现既有authorized_document内部二次刷新row可能在最初ACL检查后变成已撤权。
本增量只在新factory防御：catalog当前row/create初始与最终row每次返回后立即allowed复核，
检查到metadata返回间无await；activeFalse/主体与角色组ACL清空两个刷新反例已覆盖，不改shared ingestion。
神经慢检查后还重算current.neural_index JSON摘要与当前digest列匹配，拒绝同pin列下JSON变动。
与A既有模型/patch/输入边界合并定向99项通过；不把mock或测试数当真实模型准入。

本增量未修改冻结typed-v2 prompt/schema；后续自然语言规划可复用factory，但当前先显式模板选择形成待确认草稿。
