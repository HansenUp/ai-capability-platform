# P1 判据附属说明（sidecar 2）— QR02-B-workbench 判据修订（按父裁定 R-10）

日期：2026-11-13 19:40（Asia/Shanghai）。主判据 v1：`kb-quality-repair-p1-criteria-b3-20261113.json` **未改写**；sidecar 1（C1/QR01-P3）：`...-addendum1.md`。
本文件只记录 **B3 冻结判据自身的一处不可证伪缺陷及其修订**，不改任何生产代码、不改他人证据、不改 v1 字段。

---

## A. 被修订的判据条目

- 条目：`items.QR02.before_fail[]` 中 id `QR02-B-workbench`（v1 原文）
- v1 断言的判定表达式（B3 探针 `probe-backend-baseline.py` 内）：
  ```
  satisfied_by_fix = ("props.token" in workbench) and ("watch([query,mode" in workbench)
  ```
- **缺陷（父裁定 R-10 确认成立）**：`props.token` 是身份 watcher 的必要依赖；`watch([query,mode,…])` 是"参数变化清空旧召回"的既有机制。任何**正确**实现都会同时包含这两段字符串，因此该表达式**恒真**，实现侧无法把它翻转为通过 —— 判据不可证伪。
- 影响范围：仅该条静态代理；同组其余断言（B1–B4、P1–P3、N1–N7）均为行为断言，不受影响。

## B. 修订后的判定口径（结构/行为口径，取代上述表达式）

`QR02-B-workbench` 判为 PASS 需同时满足以下四条（均为可翻转的结构事实，B3 逐条核对源码）：

1. **存在身份/目标 watcher 且同步生效**：`watch(() => props.token, …, {flush:'sync'})`；另有 `watch(() => props.kb.kb_id)` 作目标代次。
2. **clearAll 覆盖面**：至少覆盖 `recall` / `cmp` / `evalsets` / `regressionReceipt` / `pendingCases`（以及各组 busy 与错误/提示文本）。
3. **adapter 调用经代次栅栏**：调用以 `kbFenced(fence, context => …)` 形式发起，令牌取自栅栏捕获的 `context`，**不**直传 `props.token`。
4. **卸载释放**：`onBeforeUnmount` 调 `fence.dispose()`（中止在途）。

补充（不单独计为通过条件，但作为"未放宽"证据）：文件内 `pendingRegression` 未知写锁在身份/目标切换时必须随 `clearAll` 清理（跨身份不得保留旧请求标识）。

## C. B3 核到的实现事实（2026-11-13 19:25，`RagKbRecallWorkbench.vue` SHA `b62cb6c4…`）

| 条件 | 事实 | 结论 |
|---|---|---|
| ① | 第 47 行 `watch(()=>props.token,next=>{if(fence.updateIdentity(next))clearAll();},{flush:'sync'})`；第 48 行 `watch(()=>props.kb.kb_id,…)` | 满足 |
| ② | `clearAll()`（39–46 行）清 `recall`(40)、`cmp`(40)、`evalsets`(41)、`regressionReceipt`(42)、`pendingRegression`(42)、`pendingCases`(43)、busy 组(45) | 满足 |
| ③ | `recallKb`(57)/`recallKbCompare`(73)/`fetchKbEvalSets`(93)/`createKbEvalSet`(105)/`editKbEvalSet`(118)/`freezeKbEvalSet`(131)/`submitKbRegression`(143 经 `deps.fence`) 全部走 `kbFenced` 且用 `context` | 满足 |
| ④ | 第 49 行 `onBeforeUnmount(()=>{fence.dispose();})` | 满足 |

→ 按修订口径 **QR02-B-workbench 判 PASS**。

## D. 与 R-8 的关系（不冲突，叠加）

- 父裁定 R-8（P1 期）：工作台文件内栅栏推迟到 QR06 波次，P1 以"父级卸载 + 重建"行为口径判定 → P1 期该条记 PASS(行为)。
- 本波（QR06）B2 已补文件内栅栏，R-10 将其转为结构口径 → **P2 期该条以结构口径 PASS**，不再依赖父级卸载的替代论证。
- 两条裁定不矛盾：R-8 决定"何时要求"，R-10 决定"如何判定"。v1 条目保留原文，其"静态表达式"部分作废，**行为/结构要求部分不变**。

## E. 未改动项（明确声明）

- v1 `items.QR02` 的 B1–B5、P1–P3、N1–N7 与全部不变量：**一字未改**。
- 其余四项（QR01/QR03/QR04/QR05）判据与 sidecar 1 的 C1 裁定：未改。
- B3 探针 `probe-backend-baseline.py` 内的对应表达式**未修改**（保留作为"baseline 形态探针"的历史事实；其失真已在 P1 review 的 I-07 披露，且不作为 after 证据）。
