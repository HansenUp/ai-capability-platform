# C-CAP-03/07 重判addendum（F3批B3独立判据lane）2026-11-13

状态：**已判定（改判）**。机器可读版：`capability-catalog-c-cap03-07-rejudgment-addendum-20261113.json`（不一致以JSON为准）。授权依据：capability-factory-f3-three-agent-plan-20261113 §5父预裁决（以R-KB批新KB对象证据重判知识复用口径两项）。本lane只读证据文件本身逐份独立核实，**未做任何运行**；不改冻结判据文本（capability-catalog-criteria-b3-20261112.json）与旧verdict文件（b3-final-verdict.json），仅追加本判定记录。

## 一行结论

**C-CAP-03：PARTIAL → PASS_API_LEVEL；C-CAP-07：PARTIAL → PASS_API_LEVEL。** C批verdict_distribution更新为PASS_API_LEVEL=3（01/03/07）/PARTIAL=6；blockers③（知识复用口径）解除。两项均因无浏览器操作封顶API档，不冒称PASS_PRODUCT。

## 重判证据链（R-KB批2026-11-12，同日后续批次，全部场景内用户动作新对象）

对象：`kb d9f3defc-84ad-436c-9df4-a7ab94fb32ba`（3文档）+ 挂载Agent `rkb-e2e-agent-85084` + 真实Run `run_2b818da801434565b84e`。证据根：`docs/evidence/weekly-builder-delivery-20261113/rag-factory/parent-e2e/`（live.json S1-S12 + api/*.json逐请求留痕）；R-KB批判定：`docs/status/rag-factory-b3-final-verdict-20261112.md`（12/12 PASS_API_LEVEL）。

### C-CAP-03（上传→索引→可挂载含授权）

| 判据项 | 证据 | 核实 |
|---|---|---|
| 本场景首次上传（夹具预置不计数） | s1-01建KB、s1-02/03/04三文档上传（request_id/parse_status/content_sha256） | 全新对象用户动作创建，PARTIAL主gap解除 |
| 解析片段/索引状态读回 | s1-05详情、s2-05版本chunks（text/sha256/start/end+chunking_version+embedding指纹+index_digest） | 逐字读回 |
| 成为可挂载+授权核验 | s09-05 match✅带version_fingerprint+契约；s09-10 stranger❌KB_UNAUTHORIZED；s09-11/12授权后转✅ | 可选集双向变化实证 |
| 失败出口/租户隔离 | s1-06/07/08三类失败无半写、s1-10异租户404、s1-11 stranger 404 | 齐备 |
| 字面旧链端点 | s11-01：POST /v1/rag/documents 201（document_id/parser_version=旧口径/chunk_count/status=indexed，同产品代码直接fixture） | 旧链新证亦在 |

**偏差如实记录**：主链走KB摄取API（产品化后继形态），挂载引用为kb_id@version+index_digest非旧document_id@version+sha256（意图等价：固定指纹+授权核验）；'active=false'字面阴性未注入，实证为subjects撤权（s12-11→s12-13 Run KB_UNAUTHORIZED）+授权恢复闭环——语义等价，字面项保留为可选punch。

### C-CAP-07（挂自建KB的Agent回答带真实来源引用）

| 判据项 | 证据 | 核实 |
|---|---|---|
| 真实Run回答带引用 | s12-01 create→202；s12-03事件序列（run.created→…→rag.retrieved→model.response→run.done completed） | 服务端真实Run |
| 检索真实执行 | rag.retrieved：mode=hybrid/stage_scores(bm25/vector/fusion)/stages/algorithm=bm25-cosine-rrf-v1，与挂载synthetic_rag_kb同源 | 阶段证据在先 |
| 来源绑定挂载版本 | kb_id+version=2+index_digest `859269ea…`==v2权威行digest；chunk_id/kb_doc_id/filename/chunk_sha256 | 指纹一致 |
| 引用逐字回溯 | model.response文本==检索chunk文本==s1-02上传原文（逐字）；sha256 `51efaf40…`三段一致（上传→版本chunks→Run引用） | 三段sha256+逐字双核 |
| 授权/漂移阴性 | s12-11撤权→s12-13 run.error KB_UNAUTHORIZED；s12-14回滚→s12-16 run.error KB_VERSION_RETIRED（重固定版本提示）；s12-01-deny保存侧404 | 显式失败+留痕，无静默降级 |

**偏差如实记录**：绑定形态为KB级升级契约；回答模型为local-synthetic-extractive-v1抽取式（回答=top-1块原文，判据允许"摘录或生成式"，如实标注）；run级无命中对照未单独构造（工作台级s4-11 matched=false如实已有，判据正文未要求run级，不降档）。

## 边界

仅依据证据文件独立核实（digests/事件/HTTP逐份读回），未做任何运行；仅本地合成；C-CAP-03/07冻结文本与其余七行判定不变；C批blockers①（真实执行器通道）由F3-MCP-05、②（Skill链级联）由F3-SKL-03另行收口，不在本addendum；不提交推送。
