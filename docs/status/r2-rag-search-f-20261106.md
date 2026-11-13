# F：向量/混合/重排真实UI主线验收脚本

本角色交付测试与独立fixture启动入口；真实浏览器执行与最终通过结论由主agent集中记录。当前仅语法检查通过，未将编写完成等同验收通过。

## 交付

- `scripts/start_r2_rag_search_fixture.mjs`：沿用既有显式 `--r2-rag` formal合成profile及真实迁移，独立 `r2-rag-search-*` 临时前缀和 `R2_RAG_SEARCH_INFO` 输出，不修改旧launcher或预建业务文档/Agent。
- `apps/console-web/tests/browser/r2-rag-search-mainline-ui.test.mjs`：同一通过文件选择上传的多片段合成TXT，分别创建三个Agent，显式固定vector、hybrid及hybrid+rerank配置。每种模式实际正式Run→来源→固化冻结→真实子Run回归→范围明确的报告→只读闸门→持久100%放量。
- vector查询使用合成概念词表支持的“质保时长”，与原文“保修期限”非相同词面；hybrid及rerank使用原文相关查询。BM25、向量、融合、规则重排均断言实际表格候选，未启用阶段断言无表格。
- 从实际页面读取流水线摘要，再与显式预览中展示的 `rag_evidence.pipeline_digest` 比对；冻结元数据显示检索模式与重排意图。未知结果保持现有本人回执核对路径。
- 最后对已发布混合重排Agent验证无命中；停用同一知识文档后旧Run拒读，三种已发布Agent的旧报告均不能再次放量。

所有业务操作使用可见页面控件；无 `page.request`、路由mock、隐藏响应提取、直接业务API/DB代办。网络监听仅记录方法/路径/状态。合成令牌仅登录输入，不入证据。来源/阶段/报告/持久发布行按模式分别截图；JSON与日志写入本批独立目录。

## 验证与范围

两个新增JS文件 `node --check` 通过。F不自行启动长期服务，不提交推送；主agent负责新数据库全链执行、失败修正、旧keyword/纯文本兼容回归和固定候选复现。本脚本证明的范围仍是本地合成特征哈希向量、BM25/RRF和可解释规则重排，不是预训练语义embedding或神经重排。算法真实改序由B专项单独验证，页面证明实际阶段来源。
