# selected P1片独立判据冻结（B3，2026-11-11）

状态：FROZEN_UNISSUED。权威内容以同名JSON为准，本文件为摘要。计划：docs/design/selected-p1-three-agent-plan-20261111.md；P0判定：docs/evidence/weekly-builder-delivery-20261113/selected-p0/b3-final-verdict.json。新增C-SEL-11..15；旧C-SEL-01..08与P0判定不修改、不改判。

## 判据组（5条，3组，均frozen_unissued）

| ID | 组 | 判据（可证伪核心） | 证据分档/达档 |
|---|---|---|---|
| C-SEL-11 | P1-A | 已发布selected正式Run派发点（workbench_create.py:170 persist_run）之前完成服务端fresh准入；names取自AgentVersion.config；UNAVAILABLE/REVOKED 403、SCHEMA_STALE 409可区分；拒绝零副作用（对象/revision/Run/事件/Operation/模型派发均不变，attempt仅可重试或可取消）；授权正常有成功对照 | 页面+SQLite/HTTP→PASS_PRODUCT；仅HTTP/SQLite→PASS_API_LEVEL；仅工程→PARTIAL |
| C-SEL-12 | P1-A | 回归子Run创建点（quality_regressions.py:121）之前准入；拒绝不建child Run/事件/模型派发，child/parent仅显式denied终态，不静默挂起不稀释；recheck_case只核源证据≠准入；`RUNTIME_SELECTED_ADMISSION`默认策略须书面依据+守护测试，拒绝证据须在默认策略下取得；若默认关闭则最高PARTIAL并记残余风险 | 同上；仅FLAG=1证据→PARTIAL |
| C-SEL-13 | P1-B | 新对象（非fixture/脚本预置）真实页面显式选择selected（或父书面合同变更=逐工具checkbox，页面明示）＋人工确认保存；SQLite config.tools精确同序、full4等值、扩展null/false/数组保留、revision+1一次；保存零Run/事件/Operation同链取证 | 页面必须；纯API即使持久化真实也仅PARTIAL |
| C-SEL-14 | P1-B | 同对象同revision：表单/对话双入口tool_mode=selected、effective_tools同名同序、full4全等（服务端读回权威）；unsupported工具可显式改回none并保存revision+1；两入口均需人工确认 | 页面必须；单入口或revision错位→PARTIAL |
| C-SEL-15 | P1-C | 回执各态含Runtime权威execution_kind/dispatch_state/continuation_available且与DB映射无矛盾，unknown不得为success；恢复语义二选一显式声明：真CAS/租约续跑，或read_only_reconcile且continuation_available=false、禁"续跑/重投"表述；1次派发不重发；页面unknown有核对/取消出口；通过≠C-SEL-08改判 | 页面+HTTP→PASS_PRODUCT；仅HTTP/DB→PASS_API_LEVEL；字段前端补造→FAIL |

每组JSON含criteria/evidence_categories三分档/reuse_boundary/frozen_input/risks_counterexamples/attempts=0。

## 最小验收场景（供父冻结，12条）

S1目录不可用撤权→正式Run 403零副作用；S2 PDP deny→正式Run 403 REVOKED；S3 Schema漂移→正式Run 409；S4授权正常正式Run成功对照；S5撤权→回归子Run拒绝+显式终态；S6默认策略路径（不设env）复跑S1/S5+书面依据+守护测试；S7新对象页面显式选selected+人工保存+SQLite读回；S8双入口同revision一致；S9 unsupported→显式改回none保存；S10 unknown回执三字段+页面出口；S11 unknown不重发/二次execute拒绝；S12拒绝路径模型派发计数=0。

## 必须新证（不因P0已有而豁免）

正式Run/子Run两派发点的拒绝与零副作用计数、授权成功对照、开关默认路径与守护、新对象页面显式动作、双入口同revision、unsupported→none、回执三字段各态、unknown不重发、页面unknown出口。

## 可复用旧证据边界

P0草稿执行/发布/回滚点位证据（api/032-033等）不覆盖正式Run/子Run；P0 api/052-057可作"unknown不假成功+1次派发"基线，不可作三字段证据；governed-replay CAS/字段、section48观察、compatibility allow均不可替代执行准入；selected_admission_v1/admit_agent、draft_debug、quality_replay、recheck_case可作实现基线而非通过证据；fixture seed/driver直调对象不满足P1-B。

## 关键风险与反例

准入置于persist_run之后或names取自客户端→FAIL；子Run拒绝后卡STARTING/EXECUTING或计为通过→越界；recheck_case被当准入→FAIL；页面selected仍disabled且无父合同变更→未达；勾选工具自动变selected却无明示→视合同冻结结果判；双入口同名不同序→不一致；回执三字段由Console/前端推断补造→FAIL；continuation_available=true无租约→FAIL；页面"继续执行"实为GET→冒充续跑；以FLAG=1证据宣称默认安全→违反C-SEL-12；以C-SEL-15通过改判C-SEL-08→违反不改判纪律。

## 边界与出口

仅本地合成只读工具与父单lane本地模型；不改生产代码/账本/旧判据，不重跑旧失败凑通过；不扩真实业务/远端/付费/生产/通知/提交推送；父冻结场景与frozen_input后方可执行；候选14集成后受影响重验并对照候选13b。
