# 第45节核心主线执行验收（2026-11-10）

当前结论：公开表单Q01在固定本地模型、单样本参考一致性范围内，实际完成保存→目标执行→显式固化冻结→新回归→匹配合格报告→人工10%灰度→撤回0%。自然语言完整主线、本周全部范围及真版本回滚尚未准出。WK05/06原窄准出保持，旧N01/N02 partial和N03真实答案FAIL不重投、不改判据。

## 真实用户链及证据

- 对象 `public-form-1794297259637@1`，会话 `7f7935520f904fa09219e4f9516055ce`；所有13次业务写来自实际页面控件，owner业务写0。
- 当前授权本地模型目录→四步表单真实保存→同会话隔离目标Run `run_888cf910ca9f4261b1f2`；原回答 `SYS_READY_A`，46输入/4输出。冻结人设要求A，用户输入为不同的B。
- 原目标实际CLI文件UTF8字节摘要、规范文本摘要、锁定engine/tokenizer/weight、真实argv、输出及usage，均与原保存full4、Run创建及请求/响应事件匹配。RunInput未通过生产API独立读取；公开输入重建与原created/request消息指纹匹配，真实DB链另有native0验证。不是远程硬件证明。
- 人工确认原回执、明确选择预期输出及脱敏内容、固化→新数据集 `24a3efa5-863a-4358-9ae4-09e720c45554` 冻结revision2→本人主体只读核对及显式加入0%候选。
- 原会话产品URL恢复真实质量上下文→兼容性核对→新回归 `bf27c634-6485-4f84-aef7-db7923901833`，实际新子Run `run_b39a134543e345ba9288`；子Run独立实际CLI回执匹配同full4与冻结输入，原答案A，46输入/4输出。
- 新报告 `quality:bf27c634-6485-4f84-aef7-db7923901833`，selected/verified/passed均1，publish_eligible=true；服务侧当前策略重算passed→人工10%→0%。最终同对象published/revision4/同报告引用、full4不变。0%保留本人白名单，不是下线，也不是切回旧版本。

原始记录：`docs/evidence/weekly-builder-20261110/public-form-q01-owner-01/case/live.json`、original-runtime-events及quality-child事件、两份CLI校验、浏览器清理与owner summary。B独审见`b/public-form-q01-final-independent-review.json`，C独立准出见`c/public-form-q01-independent-final-audit.json`，结论为本公开表单切片PASS。

## 改动与工程验收

运行侧新增独立 `local-cli-execution-receipt-v1`：实际提示词文件在写入后、分词后、生成后均核对原字节；回执记录实际argv及已验证快照模型锁摘要。runner把回执及run/requestseq/agent/version绑定追加到原model.response。历史request evidence与质量schema不改，旧无回执不补造；新诊断严格要求实际回执。

产品侧补原回答人工核对与显式准备新输入、原报告/Run出口和原会话URL。completed不自动判答案通过或失败；准备新输入只清本地字段，不替用户确认收口、不执行新请求。原ack、当前账本/可编辑来源、权限和unknown门槛保留。

A29定向Node及类型、真实Chrome组件1440/390/身份清除工程通过。C独立回执验证器18反例通过；CLI14、真实DB/runner3与离线归档14项定向通过。固定候选05覆盖其中受影响服务及报告/发布门槛：2113源文件、863通过/2不适用跳过/1既有依赖warning，330候选模块无工作区来源逃逸，双服务冷迁移/init、SDK及Console/Portal类型/构建通过，临时资源已移除。候选内来源未变，实际产品关键5源SHA与候选一致；验收后运营状态/清单更新单列，不当运行源码漂移。见`fixed-candidate-05/report.json`。

公开D01先前一次真实直接complete验证实际输入/标记边界通过，无Run、服务或业务写，不作为产品链证据。Q01再经真实产品目标和新回归执行；三次新增本地生成分别独立计证，远端planner本批新增0。不将其泛化为模型通用准入，也不能用它解释N03缺失的历史实际请求。

## 局限与清理

Q01是公开工程场景，不是新盲NL准入。质量仅固定本地单样本参考一致性，非事实/NLI或通用正确率；自然语言必要澄清/精确修改、新完整NL整链、既有本地RAG复核、关键实际异常、真正跨版本回滚仍待验。1440真实链操作及1440/390最终截图/无横溢已有证；未据此宣称全部390操作、错误子态或原型全量通过。

driver将报告JSON解析再归档，`min_pass_rate`的1.0经JS变为1；B按服务端typed policy重建可匹配原policy_digest，真实服务re-eval/灰度调用通过。原响应字节未保存，不能冒称policy原字节独立校验。后续归档应先保留response原文本，原Q01不重投、不修改为raw证据。

owner/driver正常退出；Runtime/Console/Vite三端口关闭，Chrome/context正常关闭及私有夹具/目录删除已核。profile只按ownedBrowser正常关闭合同，未独立核profile路径；不冒远端物理停止。无提交推送、生产、付费或通知，automation保持PAUSED。

## 周账本和下一步

风险仍HIGH，周五11月13日12:00前目标不变；周三18:00、周四12:00必验与15:00冻结不顺延、不自行削范围。当前消除了“新代码下没有正式新质量报告/产品灰度证据”的阻断；剩余重点为必要多轮与NL完整链、本地单文档RAG及关键异常、真版本回滚。按原17项账本继续三路，不能因公开表单通过把WK09或本周全部任务标完成。
