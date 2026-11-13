# RAG检索升级 D：知识库产品入口

已交付本地合成知识库中的关键词/向量/混合模式选择、显式规则重排开关、固定向量模型/维度/索引摘要和实际阶段结果。关键词旧配置和旧四项交接保持兼容；新模式通过当前授权检索返回的 `local-synthetic-rag-search-v2` 展示BM25、数值向量、RRF和规则重排四阶段各最多8个候选，并展示最终来源。最终引用顺序必须匹配所选最终阶段。固定256维特征哈希/合成概念词表不是预训练语义模型，规则重排不是神经重排。

模式、重排、问题、身份或文档变化使旧检索及挂载交接失效。新Builder提示只携带原文档标识/版本/摘要/top_k，加 `rag_mode`、`rag_vector_digest`、`rag_rerank=true|false`；E需独立重新授权并显式保存。知识页不生成质量报告。

旧文档无向量索引时保留关键词检索，提供owner显式补建入口。补建未知结果保留跨身份写锁；按原文档及正文索引摘要GET读回，再通过只读validate核验确切向量引用，最后本人ACK收口。404不解锁，不自动重投。服务端损坏索引拒绝覆盖。补建后需要显式检索才能交接。

文件：`RagKnowledge.vue`、`rag-knowledge.ts`、新增 `rag-search-stages.ts` 与共享 `RagSearchStages.vue`；E直接复用共享阶段组件。共享router/CSS/SDK/后端未改。

定向验证：`node --test apps/console-web/tests/rag-knowledge.test.mjs` **10 passed**，日志 `docs/evidence/r2-rag-search-20261106/d-knowledge-unit-final.log`；Console `vue-tsc --noEmit`通过，日志 `d-types-final.log`。新增 `r2-rag-search-knowledge.test.mjs` 两个routed页面契约（切模式撤旧阶段/交接、未知向量补建404不解锁重投）仅语法检查，交主agent集中实际执行，不能冒充真实业务全链通过。

主线完整UI、权限/异常集中回归、截图与固定候选由主agent统一验收。本任务未运行服务、未接真实业务/外部模型、未提交推送。

## H独立审查追加：晚到检索结果的查询范围（已修复）

H发现查询输入在busy期间可修改，而原 `runSearch` 只按身份generation验证，旧查询结果晚到会重新建立来源和挂载资格。已捕获实际发送的trimmed query、query/mode/rerank/document/version/文本及向量摘要签名，并使用查询/模式/重排变化及文档选择时递增的单调searchEpoch；响应在解析和赋值前必须同时匹配原签名及epoch，条件变化即丢弃并提示重新检索。ABA回到相同查询也不能复用旧响应。查询输入busy禁用仅为辅助，不能替代响应绑定。

新增第三项routed页面契约：延迟HTTP响应，程序化DOM输入事件绕过disabled修改问题，再交付旧响应，断言结果/阶段/挂载链接均不恢复。该项已语法检查、修后Console类型检查通过，实际运行交父agent集中记录。此前10项helper结果不冒充此新增浏览器测试已执行。
