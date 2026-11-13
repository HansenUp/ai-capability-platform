# 本周双链研发：首批配置与真实模型表单验收（2026-11-09）

用户已批准三路并行直接实施，计划见 docs/design/core-demo-three-agent-plan-20261109.md，实际状态见 docs/status/core-demo-three-agent-20261109.json。本记录不是完整平台或自由NL完成声明。

## 已消除的主线阻断

新建默认显式tools=[]，页面允许明确选择无业务工具/继承默认；旧省略tools仍继承原业务工具，不静默迁移既有版本。Runtime普通文本质量沿原范围只接纳明确无业务工具，合法只读工具仍走原严格profile；基础工件工具另计。前端重复名称拒绝，不去重修复。

质量兼容明确三类工具原因，提供同对象配置/调试入口；unknown和在途锁仍禁止导航/自动重发。首集成发现新next_action破坏前端严格enum，已恢复旧resolve_unavailable，仅reason_codes具体化，补真实parser→help测试。未公开异常原文。

## 实际表单链结果

1. 工程mock链：真实页面新建、保存、Runtime、固化冻结、0%候选、新回归1/1、同合格报告10%→0%。首ACK/发布驱动采证方法错误保留，同原对象只读恢复，未重目标Run。此链只证明编排。
2. 新真实本地模型表单链：通过实际目录选择本地Qwen0.5B，原Run run_128815f10d3442c89d2e completed并ACK；原回答/55in4out与模型/来源绑定，显式固化冻结后新regression 49975a6c-803a-44ae-bbb2-83a539dc43a3真实child run_34cd4f81c8bd49b38d43 fresh_inference且1/1通过；同report quality:49975a6c-803a-44ae-bbb2-83a539dc43a3 eligible，实际10%PUT200→0%PUT200。两次目标推理已释放通道。

安全证据：docs/evidence/product-mainline-c-20261109/form-local-c01-bounded-final-audit-safe.json。质量范围为local-standalone-generation-reference-v1参考一致性，非通用事实/NLI/真实业务质量，也非自然语言Builder准入。完整跨页无需手填引用的产品衔接另核，不以脚本拼接导航代替产品出口。

## 定向集成

父当前配置组合84Python通过（1既有弃用warning）、36Node通过、Console类型与构建通过（354模块）；非全平台测试或整树最终固定候选。准确命令/终态来源与9项配置源码摘要见 docs/evidence/core-demo-integration-20261109/parent-configuration-checks.json。原型181编号/HTML不变，既有未提交修改保留，未提交推送。

## Builder实际进展与未完成

B已实现分阶段需求/原文引用/实际观察引用/平台编译的独立原生软件模块。A独审发现模型手算SHA和未知观察静默过滤，修复后模型只选服务端enum，实际CPP3阶段10个正负成员验证符合预期。首30pure/CPP转换结果仅属于相应冻结源。

当前仍未接入真实新profile、ToolBroker签名回调、当前授权/同源重验、终态采集与独立native proof。显式config命名字段赋值的外层路径表达正在补通用source reference，新Console纯validator随最终合同编写；不改原独立oracle。完整5步实际提示预算尚未预检，新NL原START尚未执行。旧V24/NL04失败与NO_GO保持。

下一批父优先完成共享接线，A独立guard/采样审查、B对应编译/回调合同、C新独立UI判据与驱动；先scripted真实Runner验证，再单lane实际新NL。不得以独立helper、测试数或手动配置成功代替对话创建完成。

边界：本地合成、旧自动化保持PAUSED，不真实业务/付费/生产/通知/提交推送，不扩大完整R3–R9。


## V18固定候选与原始验收启动（2026-11-09T09:58:17.092871+00:00）

工具配置与质量策略一致性及真实本地表单链已有界通过。V17原C01冲突字段失败、unknown及同Run显式取消保持原事实。V18用互斥采样对象及16位本地选择引用减少派生目录，完整原文、typed配置、工具结果与全摘要不截断；新独立C02五态665/3494/1210/1745/2041加512均低于6144。新增Runner受管只读工具异常失败终态，显式当前人类终态核对/CAS收口；独审修复长规划busy禁用原Run停止。

候选1归档软件456Python/78Node、双冷及构建通过，但因两处有意修订产生源码漂移，整体FAIL保留。候选2完整2107文件、546生产源，460Python/78Node、303来源模块、双冷/SDK与双端类型构建通过，来源逃逸/源码漂移/native尝试均0，临时资源已清理。两个mounted HTTP新交互用例仅工程mock，不当作真实native治理。

随后仅授权新C02一次原UI START，request `069d14f7-1887-48a0-85ae-8a5df29b9da7`，原Run `run_76c8c13549614be58c3eaa980085dffc`；当时running，无提案/保存结论，模型尚未准入。单lane归C，其他业务写禁，严格完成后再进入人类保存。见 `core-demo-three-agent-20261109.json` 的实际最新状态。
