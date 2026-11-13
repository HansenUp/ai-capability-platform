# F3批判据冻结（B3独立审查：MCP Schema同步评审+调用测试台+Skill沙箱）2026-11-13

状态：**FROZEN_UNISSUED**（2026-11-13T09:04:53+08:00）。依据 capability-factory-f3-three-agent-plan-20261113（范围§+父预裁决Q1-Q6）与 capability-factory-design-20261112 §2/§3/§5/§8；风格沿 rag-factory-criteria-b3-20261112 与 capability-catalog-criteria-b3-20261112。判据全文（criteria/evidence三档/pass_tier_rules/frozen_input/reuse_boundary/反例/design_rulings）见 `capability-factory-f3-criteria-b3-20261113.json`；本文件为摘要，不一致以JSON为准。B3只读源码，不改生产/账本/旧判据。

| ID | 组 | 通过口径要点（PASS_PRODUCT） | 必备反例锚点 |
|---|---|---|---|
| F3-MCP-01 | 手动同步+不可变快照 | 显式同步经真实HTTP拉取server工具Schema→快照版本权威行（digest/逐工具schema/操作者）；改写409；迁移纯增量零diff | **假同步**；**快照原地突变**；迁移篡改 |
| F3-MCP-02 | diff三分类 | 服务端对两快照计算新增/变更/删除（参数级明细）+空diff如实；独立重算可对账；纯读无副作用 | **假diff**；漏报参数变更；diff带副作用 |
| F3-MCP-03 | 评审确认/拒绝 | 确认→published新schema_version+能力定义更新+归因留痕；拒绝→旧版保持；无新状态机（published/retired复用+快照不可变） | **绕评审静默更新**；拒绝失效；无归因留痕 |
| F3-MCP-04 | 漂移阴性 | invoke侧manifest_drift 409保持+准入侧旧digest SCHEMA_STALE 409；评审后消除正链；拒绝稳定code+零副作用 | **漂移不拒**；**静默切换**；无痕 |
| F3-MCP-05 | 调用测试台真实通道 | 表单=published快照Schema生成；经网关真实HTTP transport到达回环server（tools/call≥1到达记录+响应回传+服务端计时耗时+错误态原样）；如实标注本地合成档 | **假调用**；**local合成执行器冒充**；表单脱离schema |
| F3-MCP-06 | test标记+write防护+审计 | test标记服务端强制到达server可核验；不产生业务写（server状态不变+Run/ToolOperation计数0）；write级须dry_run否则409+留痕；原始/脱敏/审计三可读 | **测试台产生业务写**；**write无dry_run仍执行**；**无审计留痕**；标记可豁免 |
| F3-MCP-07 | D8衔接契约指纹 | schema新版本/评审态入挂载契约指纹（schema_digest扩展或对齐），服务端从权威快照产生可对账；旧指纹准入409不静默迁移；ticket.*回归不破坏 | **指纹无schema维度**；指纹不同源；静默迁移 |
| F3-SKL-01 | 沙箱真实试跑 | scanned态对象在隔离环境（禁网/禁工具/禁remote-code）真实执行声明样例；input→output/错误/耗时记录；失败出口；重复对照 | **假沙箱**（模板/静态回显）；沙箱越界；失败伪装成功 |
| F3-SKL-02 | 沙箱边界 | 仅append-only sandbox记录（审计可读、与评测结论可区分）；status/事件零变化；eval-result仍走既有回放复核；S9状态机零改动回归全绿 | **沙箱逃逸进S9**；**沙箱产生评测结论**；**S9被改动**；半写阻断 |
| F3-SKL-03 | Skill真实全链 | 同对象一条链：录入→沙箱→eval回放→异人approve（禁自批403阴性）→listed(manifest_sha256)→Builder挂载保存回读→运行行为差异→revoke SKILL_REVOKED+410+越权409（解锁C-CAP-02高档/05/08） | **自批**；旁路listed；**revoked仍生效**；夹具冒称；配置冒称生效 |

必备反例20类全覆盖（43条反例分布于10组）：假同步(01)/快照原地突变(01)/假diff(02)/绕评审静默更新(03)/漂移不拒(04)/静默切换(04)/假调用(05)/local冒充(05)/测试台产生业务写(06)/write无dry_run仍执行(06)/无审计留痕(06)/指纹无schema维度(07)/假沙箱(01SKL)/沙箱逃逸进S9(02SKL)/沙箱产生评测结论(02SKL)/S9被改动(02SKL)/自批(03SKL)/旁路listed(03SKL)/revoked仍生效(03SKL)/夹具冒称(03SKL)。

## 裁决（父预裁决Q1-Q6适用+B3新增R1-R6，全文见JSON design_rulings）

- Q1 调用档位：真实通道档=网关真实HTTP transport到回环server（本地合成），TOOL_DISPATCH=local保留为Run回退、不得冒充；write级默认拒绝除非声明dry_run。
- Q2 评审流转：pending快照+diff→确认published新schema_version/拒绝保持旧版；准入SCHEMA_STALE复用；无新状态机。
- Q3 沙箱边界：仅审计记录，S9状态机零改动。
- Q4 存储：快照不可变版本表纯增量迁移（计划称0025模式对齐0024），B2写父审批。
- Q5 定期同步：本批仅手动+漂移检测，定时轮询留F4。
- R1 test标记：服务端强制+server侧可核验；不产生业务写=server无持久业务变化+Run族行计数0。
- R2 两层分离：probe可变健康字段（漂移检测）与不可变快照并存；能力定义schema版本只能经评审确认变更。
- R3 沙箱执行域：本地合成隔离（禁网/禁付费/禁remote-code），失败不阻塞正式链，记录append-only永不进eval复核。
- R4 测试台不是Run：不创建Run/RunEvent/ToolOperation；经网关/invoke时PDP与require_compliant_tool全生效（非旁路）。
- R5 迁移落位：网关链(0001-0003)与runtime链(..0024)两链并存，快照表宿主与编号由B2摸底定、父审批——判据固化不可变/纯增量/父审批三属性，不固化编号。
- R6 漂移两处各证：invoke侧manifest_drift 409（既有）+准入侧SCHEMA_STALE 409（评审发布后旧digest）；不新建拒绝码。

## 给B2的接线要点（详见JSON risks_and_dependencies）

1. 同步API复用fetch_manifest/mcp_call真实HTTP；快照表模式对齐0024（R5落位父审批）。
2. 测试台经网关/invoke真实链，不新建transport；test标记/409防护/审计类型可区分。
3. 沙箱执行器隔离域+审计模型；S9链零改动回归为通过先决。
4. 契约指纹扩展口径（schema_version/评审态入digest输入）书面冻结后落F3-MCP-07 frozen_input；admission/compat形状不破坏。
5. 行号以B2摸底当日实测为锚（本文件source_review_inputs以函数/路由名为锚，并发lane行号会漂移）。

完成出口：10条均有源绑定证据或显式PARTIAL/FAIL；MCP链与Skill链各至少一条同源可对账端到端（S1→S7 / S10）；S9零改动+旧路径回归（ticket.*/notes.fetch/旧RAG）为先决条件；不冒称F4/完整能力工厂/真实MCP生态；仅本地合成，不提交推送。C-CAP-02/05/08的verdict升级与C-CAP-06漂移punch收口由后续verdict显式处理，本判据不改旧判定。
