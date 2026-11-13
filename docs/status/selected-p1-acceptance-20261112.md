# P1片 selected链partial补齐 验收报告（2026-11-12）

执行人：primary B ＋ 子agent B1/B2/B3（父独占共享入口、最终集成、单lane验收）。基线：`fixed-candidate-13b`；权威候选：`fixed-candidate-14`。

**结论：PASS_WITH_PARTIAL**。三项达产品档、一项API档、一项PARTIAL；0 blocker；9条 punch list 全列。

## 1. 判定结果（B3独立终局）

| 判据 | 判定 | 依据 |
|---|---|---|
| C-SEL-11 正式Run准入零副作用 | **PASS_PRODUCT** | 页面发起正式Run准入通过并执行（`run_15df4842d0414b41bc5f` 含五阶段工具事件）；撤权后 403 且 **SQLite 直读前后计数全等**（Run 4→4、RunEvent 38→38、ToolOperation 0→0、Attempt 4→4、AgentVersion revision+四字段全等、模型派发0）；恢复后 4→5；默认策略 env∈{未设,0,1} 参数化均拒绝 |
| C-SEL-12 回归子Run准入 | **PASS_API_LEVEL** | 正向 `run_b005395d3d5846ef9899`（pass_rate=1）；撤权重取：409 `code=CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE`；零副作用（Run 8→8、RunEvent 99→99、ToolOperation 1→1、Attempt 1→1、regression 1→1、revision=2全等、模型0）；**留痕可读** id=131（reason_code=UNAVAILABLE、stage=start、purpose=regression_child、zero_side_effects=true、catalog_digest=null如实）；恢复可再建 |
| C-SEL-13 页面显式选selected+保存 | **PASS_PRODUCT** | 真实浏览器 `/manage/builder`：对象由**页面选择产生**（非seed），rev 1→2→3，tools 由显式勾选产生 |
| C-SEL-14 双入口同revision+unsupported改none | **PASS_PRODUCT** | 双入口同 revision 读取一致；unsupported 显式改回 none 保存成功（tools→`[]`） |
| C-SEL-15 三字段+恢复如实标注 | **PARTIAL** | 三字段存在、`continuation_available=false`+`recovery_semantics=readonly_recovery`、伪造被拒；但**全证据树无 `dispatch_state` 的 prepared/committed/unknown 实证**（仅 `none`），unknown 页面出口未验 |

## 2. 本片发现并修复的真实缺陷（4个，均带反证或零副作用硬证据）

1. **D1 `execution_kind` 跨服务异源**：Runtime 从 `t_agent_version` 推、Console 从 console 表推 → selected 版本**首次 0% 发布必然 502**。修为 `purpose→execution_kind` 单一映射（publish_gate/draft_run/formal_run/regression_child），严格校验不放宽。
2. **D2 `reuse.py` 绑定异源**：兼容预检用 `LOCAL_TOOLS` 比对网关冻结绑定 → 恒 `recapture_required` → **回归正负两态均不可达**。修为复用 `_fresh_binding`（不新造规则）。
3. **质量409 丢 code**（同类第3次）→ 稳定 code 透传。
4. **拒绝无留痕（审计缺口）**：start级与child级拒绝均无持久化痕迹 = "静默拒绝无痕"。修为两路径写 `t_audit`（未新建迁移）+只读端点+Console转发+页面只读区块。

**结构性收口**：新建 `runtime_denials.py` 统一拒绝透传（白名单状态原样、`{detail,code}` 原样、缺码可由前缀还原、绝不编造、不可归因→显式502），本批 **3模块4处**收敛。

## 3. C-SEL-12 判据修订（B3裁决A，带强制补偿）

原期望"parent显式终态/child `DENIED_`/revision+1"在**更严格的 start 级零行拒绝**下设计上不可达。经B3裁决采纳修订，但强制补偿 R1–R5 全部落地：
R1 修订入账 ✓ · R2 code同源 ✓（页面可见性**未达**，降为展示差异）· R3 两路径留痕 ✓ · R4 同链重取 a/b/c/d ✓ · R5 契约测试维持 ✓（65/77/13 实跑复现）。

修订未放松任何安全属性：child 级 `DENIED_REVOKED` 保留为契约测试覆盖，非产品必达。

## 4. 证据完整性更正（主动，2026-11-12）

B3独立核实发现三处**我方表述过度**，已更正并留痕（`live.json:evidence_corrections` + `summary.md` 更正节）：
1. `page_shows_code` 原 `true` → **`false`**（截图页面仅通用文案，code 只在响应体）
2. `api/b-052..055` 为 401 空转，标注无效待重取
3. relay 覆盖范围由"Console统一出口"更正为 **3模块4处**，10+入口未纳入

## 5. 未验/不宣称

- 完整R2 / 26项 / 39项 / WK04全量 / R3–R9（not_claimed）
- C-SEL-15 全态回执与 unknown 页面出口（最高PARTIAL）
- PDP deny→REVOKED、Schema漂移→SCHEMA_STALE 在正式Run/回归派发点的产品级可达性（仅契约测试；夹具无"PDP deny 且目录不变"注入）
- 准入拒绝 code 的**页面可见性**（页面仍显示通用文案）
- Console 预检门留痕的**页面可读性**（写入 `t_console_audit` 新 action，未接入面板所读端点）
- relay 全Console收口（10+ 入口在清单外）

## 6. 权威候选

**候选14**：PASS。`docs/evidence/weekly-builder-delivery-20261113/fixed-candidate-14/`
- archive sha256 `df31608f82f3a4e3fcf71ccbd5d6b438d734c0c5705cc2a8ac63e5ffdcad226e`，**2262 文件**
- 冻结计数：Python **1402 passed/2 skipped**、Node **254/254**、冷迁移 runtime `0023` / console `0018`、构建 sdk19/console234/portal90 全 exit 0、漂移 false、临时资源清理
- 补充隔离验证（单列不并入冻结计数）：runtime **65** + console **81** + node **13**（tristate 合计18/18），逃逸 0
- 确定性：连续两次重建 archive/manifest/inventory 三 sha 一致
- 既有失败披露：`test_builder_public_semantic_matrix_independent_c.py` 9 failed，与候选13b 字节相同（drift=0）

## 7. Punch list（9条，交后续片）

**P1**：①C-SEL-15 补 `prepared→committed/unknown` 真实回执 ②unknown 页面出口（显示unknown+核对/取消+不重发） ③准入拒绝 code 页面可见（或书面固化展示差异） ④Console 预检门留痕接入面板
**P2**：⑤默认策略路径重取03-b ⑥Console/Runtime 码映射依据记录 ⑦relay 扩面或书面固化"有意保留"清单
**P3**：⑧保存失败态UI/无授权写入取证/对话入口真实保存 ⑨证据卫生（401空转重取）

## 8. 边界

仅本地合成；模型派发 0（除验收中本地真实生成按既有锁定资源）；不接真实业务/付费/生产/通知；**未提交推送**；未降判据、未改 oracle、未重投旧失败。
