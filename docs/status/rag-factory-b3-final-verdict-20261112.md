# R-KB批 B3终局判定（R-KB-01..12，2026-11-12）

判据：`docs/status/rag-factory-criteria-b3-20261112.json`（FROZEN）。机器可读版：`rag-factory-b3-final-verdict-20261112.json`。

## 一行结论

**12/12 条 PASS_API_LEVEL，0 PARTIAL，0 FAIL**（真实fixture进程HTTP+权威SQLite+真实Run；PASS_PRODUCT需浏览器操作本批未做，不冒称）。必备反例七类全部有对照/阴性证据覆盖。

## 证据构成（独立抽查）

1. **父单lane E2E**：`docs/evidence/weekly-builder-delivery-20261113/rag-factory/parent-e2e/live.json`——section48同参fixture，26步0失败，逐请求留痕 `api/*.json`（建KB→多文档→真实预览→v1/v2不可变版本→召回工作台四模式/参数/spans→EvalSet冻结→既有质量链回归（命中=passed、未命中=not_passed）→管理页聚合/授权闭环/重索引→D8契约→Builder match ✅/❌四类→console/runtime双重保存发布门禁→KB挂载Agent真实Run回答带引用→回滚→撤权/漂移Run拒绝→子集成本变化→旧链复现）。
2. **fixture权威DB直读抽查**：5类KB denial审计行（UNAUTHORIZED/NOT_READY/FINGERPRINT_DRIFT/BUDGET_EXCEEDED/VERSION_RETIRED）全留痕；回滚审计 `digest_unchanged=true`+retired清单；evalset frozen+物化dataset+digest；v1-v4不可变版本行；answer Run完整事件序列。
3. **B2十二项测试**（接线后复跑12/12）+ **50文件RAG回归 847/6 与B2 S11基线逐条相同**（5失败=既有本地neural环境503；1失败stale头断言"0022"系B2移交父决定项，已改为动态head断言修复）。
4. **B1前端**：全量1191/1191 + `npm run build`（vue-tsc）通过。

## 父接线（B2交父点全部合入）与父补齐

- B2交父点：`main.py` rag_kb_v1注册（18端点）；`rag_validation.py:44-58` validate() KB分发；`execution.py` prepare()/validate() KB分发+`kb_expected`确定性重算；迁移0024父审批执行=冷迁移fresh SQLite→head=0024（5表+legacy保持，`parent-e2e/migration-0024-cold-upgrade.txt`）。
- **父补齐（超出B2交父清单的集成缺口，逐条file:line）**：
  - `rag/quality.py:130-186` validate_run KB分支——不做则KB回归child全数not_verifiable，R-KB-05无法诚实判定；
  - `quality/regression.py:257-271` kb_evalset用例绑定pin；
  - **console门禁**：B2报告"console rag_mounts保存门禁即天然覆盖KB引用（Console零改动）"论断**不成立**——`rag_mounts._validate_config:18` 在 `synthetic_rag` 键缺席时直接返回None跳过门禁；父补 `rag_mounts.py:67-104` KB分支（→POST /v1/rag/kb/validate）+ `draft_service.py:125`/`main.py:397` 触发条件，否则KB挂载保存完全绕过预检（R-KB-10 将为FAIL）；
  - `AgentBuilder.vue:298,302` KB挂载保存走saveMountedDraft+终端用户令牌（否则产品闭环不可完成）。

## 夹具限制（如实记录，非产品缺陷）

- **section48 no-model屏障误伤旧search**：`scripts/section48_tools_browser_fixture.py:61` 将 `runtime.rag.generation.complete` 无条件替换为 forbid_native，而 `/v1/rag/search` 端点对无生成配置的抽取式引用也调用 complete（`rag_validation.py:91-93`）→ 主fixture上旧search 500（`api/s11-00-section48-barrier.json`）。同代码在无section48的直接fixture上旧链200逐字复现；50文件回归亦佐证。C批同参fixture未触碰旧链故未暴露。
- console-api 1项失败（h8 bookmarks capture receipt 409）为前批WIP文件 `builder_capture_recovery.py`，与本批改动路径无关（本批未触碰该链路）。
- neural KB版本路径未fixture级验证（本机neural环境既有503，与50文件套件5失败同因；B2代码+单测覆盖"不可用如实"分支）。

## 分条判定

| 判据 | 判定 | 关键证据 |
|---|---|---|
| R-KB-01 KB一等对象 | PASS_API_LEVEL | S1全链+失败出口+租户隔离 |
| R-KB-02 四步向导真实 | PASS_API_LEVEL | 预览↔chunks逐字+confirm 422+指纹入版本 |
| R-KB-03 不可变索引版本 | PASS_API_LEVEL | v1/v2序列+旧版本复现+stale 409+DB版本行 |
| R-KB-04 工作台真实打分 | PASS_API_LEVEL | 四模式/参数diff/span回溯/无命中+B2阶段逐值相等 |
| R-KB-05 EvalSet→回归 | PASS_API_LEVEL | 绕冻结409+冻结物化+children=[passed,not_passed] |
| R-KB-06 真版本回滚 | PASS_API_LEVEL | DB审计digest_unchanged+收敛+前滚+漂移Run拒绝 |
| R-KB-07 KB管理页 | PASS_API_LEVEL | 服务端聚合+授权闭环+重索引新版本 |
| R-KB-08 D8契约 | PASS_API_LEVEL | 指纹==digest+成本随内容变化+自报忽略 |
| R-KB-09 Builder匹配 | PASS_API_LEVEL | ✅指纹+❌四类+授权修复闭环+同源判定 |
| R-KB-10 预检不可绕过 | PASS_API_LEVEL | 三处门禁+无令牌401+四类denial+留痕 |
| R-KB-11 旧链兼容 | PASS_API_LEVEL | 直接fixture逐字复现+50文件零diff（主fixture正向被section48屏障阻断，如实归档） |
| R-KB-12 错配阴性 | PASS_API_LEVEL | 保存侧4类denial+执行侧撤权/漂移Run失败+5类审计行 |

如实说明：R-KB-11 旧报告读回与 R-KB-12 超预算执行侧Run两项证据由既有回归测试与同源代码路径（kb_expected→kb.validate_reference）覆盖，本轮E2E未单独构造（判定不受影响，构成已注明）。

## 边界

仅本地合成；synthetic特征哈希如实标注非预训练语义；不真实业务/付费/生产/通知/提交推送；不冒称完整R2/F3-F4/生产知识平台。
