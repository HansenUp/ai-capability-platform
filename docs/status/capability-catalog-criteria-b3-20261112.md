# C批能力目录产品化·B3独立判据冻结（C-CAP-01..09，2026-11-12）

状态 FROZEN_UNISSUED；唯一详版 [capability-catalog-criteria-b3-20261112.json](capability-catalog-criteria-b3-20261112.json)。只读源评审产出，未改任何生产代码/账本/旧判据。

| 判据 | 主张（可证伪） | 关键反例（判FAIL/PARTIAL） |
|---|---|---|
| C-CAP-01 MCP工具录入 | 产品页注册回环server→服务端真实探活（tools/list+manifest哈希+逐工具写规范校验）→带审核态入cg_capability；成功/失败双态+409重名+提交人归因 | 假目录；旁路注册（直入目录/seed冒称）；夹具预置；前端假探活 |
| C-CAP-02 Skill录入 | 页面上传→服务端扫描→评测复核→复用S9异人approve→签名listed；revoke即时；版本不可变 | 旁路直入listed；自批；种子listed包冒用户上传；治理字段取自请求体 |
| C-CAP-03 知识库建设 | 页面上传TXT→解析/切分/索引状态可见→chunks可读回→Builder可选集出现；失败出口与未知锁保持；授权真实 | 夹具文档冒上传；假索引digest；上传后选不到；授权不生效 |
| C-CAP-04 目录管理 | 统一目录页三类能力列表/详情/版本/授权状态＝权威存储单一真相；审核动作真实写状态+留痕；不可用如实展示 | 假目录（前端常量）；双真相；审核只改前端；旁路状态 |
| C-CAP-05 Builder集成 | 第3步从目录选自建工具/Skill/知识库（白名单退役为对照）；full4/config.tools/skills/synthetic_rag保存回读一致；准入names覆盖目录工具；ticket.*不回归 | 白名单冒充目录；录入后选不到；保存丢引用/改写；准入对新工具'无判定'或UNSUPPORTED_TOOL |
| C-CAP-06 运行见效-工具 | 调试Run真实调用自建工具：五阶段事件（requested→decision→executing→executed→result）+回环server到达证据+漂移409+未选404 | 运行无真实调用证据；回放/echo/ticket.*冒名；Console补造事件；漂移不拒 |
| C-CAP-07 运行见效-知识 | 挂自建知识库Run回答带引用，chunk逐字回溯上传原文；按保存配置真实检索；无命中如实 | 无检索的'引用'；伪造引用（文本不在文档）；偷换语料（sha256不符）；知识页截图冒Run |
| C-CAP-08 运行见效-技能 | 挂自建Skill按S9语义生效：lock(manifest_sha256)冻结+可观测行为差异（挂/不挂对比）；revoke→SKILL_REVOKED；越权声明409 | 配置冒称生效；revoked仍运行；无lock绑定冒S9语义 |
| C-CAP-09 阴性-撤权下架 | 三类撤权/下架后：准入+执行拒绝（稳定code）+零副作用（C-SEL-11口径计数）+留痕；binding残留不可绕过；工具类恢复成功对照 | 撤权不拒绝；撤权后仍建Run/派发；拒绝无痕；借section48 binding绕过目录授权 |

**必备反例八类全覆盖**：假目录（01/04）、旁路注册（01/02/04）、白名单冒充目录（05）、夹具预置冒称录入（01/02/03）、录入后Builder选不到（03/05）、运行无真实调用证据（06/07/08）、撤权不拒绝（09）、借section48绑定绕过（05/09）。反例总计46条（各组内含额外反例）。

**最小验收场景 CAP-S1..S16**（16个，供父冻结，见json minimal_scenarios）：注册双态S1-S3、Skill全状态机+三阴性S4-S5、知识上传/授权S6-S7、目录一致性S8、三类选取保存回读+准入S9-S10、五阶段调用S11、引用回溯S12、行为差异+吊销S13、撤权零副作用/留痕/binding残留/恢复对照S14-S16。

**给B2的接线问题清单（Q1-Q7，C0只读初步结论，以B2 file:line为准）**：
- Q1 工具审核态：POST /capabilities直接写status无审核流转；'审核通过'合同（activate+upsert即审核 vs 新增pending→published）须父冻结。
- Q2 section48 binding：GET /capabilities?names=取binding(core)∩names；自建工具无core binding则目录与执行发现不可见；PUT bindings为admin API，产品链谁调用、binding（发现注入）与目录授权（PDP/状态）如何分离。
- Q3 准入白名单扩展（最大单点风险）：selected-admission.ts:22硬编码['ticket.get','ticket.search']；不扩展则05止步PARTIAL、06阻断。
- Q4 Skill调试Run生效语义：resolve/lock在发布时；调试Run挂Skill如何生效需摸底（08允许按父冻结边界如实降档）。
- Q5 RAG表单侧typed链P1遗留：确认authored链不拒绝用户知识库挂载保存（阻塞则07降PARTIAL）。
- Q6 五阶段对目录工具同形性：toolbroker对非ticket.*名是否同产五阶段（含闸口resource属性组装）。
- Q7 下架拒绝语义：by_name/list_published已强制published（catalog.py:87-92/db.py:294-300，下架=404）；PDP deny与binding残留权威顺序需file:line固化。

**边界**：仅本地合成（MCP用回环server）；复用S9/网关PDP/RAG/P1准入不另建；不改旧判据与判定；模型沿既有锁定资源；不真实业务/付费/生产/提交推送；本文件判据须父冻结场景与frozen_input后方可执行。
