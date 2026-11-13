# R2执行约束批验收（2026-11-06）

当前范围：用户已授权④Agent并发、严格输出Schema、实际上下文分区预算及前端交互。保留R0–R9，⑤正式质量链和⑥39项总复核不自动扩建；R2整体未完成。**本批本地合成验收通过，R2整体未完成。** 源码已固定为1106文件候选，最终回归与解压复现一致。

## 实现与用户出口

| 原型关联 | 前端操作与服务端结果 | 保留边界 |
|---|---|---|
| console.agents.06、builder.02/05 | 搭建第二步填写Agent并发上限；显式保存/发布快照；Runtime统一创建事务做tenant+Agent跨版本原子准入；满额409且无半个Run；工作台明确拒绝回执→本人ACK | 当前实际竞争验收为SQLite独立连接；MySQL实现未接外部数据库实测。逻辑活跃Run限制不证明供应商物理进程并发 |
| console.builder.02、debug.01 | 编辑安全子集JSON Schema；保存/发布/执行均校验；先完整接收轮次再释放验证通过的最终JSON，非法JSON/字段不符/截断/异常失败，取消不标通过 | 严格模式不实时逐Token交付；native自持循环不支持平台屏障时拒绝。Schema不会自动注入人设，工具执行副作用不会被最终输出失败回滚 |
| console.builder.03/05、debug.03/04 | 编辑总量＋七分区上限与完整性要求；实际逻辑输入计量超限或未知时在调用前拒绝；正式调试/Run显示已读请求限额和分区/拒绝 | 仍为估算，精确provider/媒体及原生隐藏上下文保持未知；不可完整计量的模型压缩/Hook等仍拒绝 |
| console.runs、release相关 | 同Run不可变配置/Schema摘要/单轮状态/并发创建元数据；保留原模型pin、资源授权/版本与revisionCAS | 原型全量视觉、组织树、质量证据、共享工件恢复等仍未收口 |

输入整数范围：并发1..1000；分区/总量1..2000000。不存在配置沿用旧行为；配置存在时null/布尔/未知字段不能静默关闭限制。并发限额按活跃Run中最严冻结约束与新请求限制取小值；旧无配置版本不能绕过活跃限制。submitted/working/input-required/auth-required占槽，失租约/接管不释放，终态提交后释放。

输出安全子集为有限Draft2020-12：显式type，object显式additionalProperties:false，array显式items；禁止引用/正则/format/组合等不支持关键词。Schema≤32KiB、深度12、256节点；输出≤256KiB/1024事件、JSON深度32/10000值。重复key/非有限数/缺结束或Usage/多Usage均失败；失败原文不进入SSE、MODEL_RESPONSE正文、历史或Trace，已报告真实Usage保留。工具编排轮不当最终JSON通过，普通未启用模式流式行为兼容。

前端非法原文跨字段/步骤保留，禁用下一步和保存；高级JSON同步，未知扩展字段保留。服务端422配置拒绝保持可修正状态，不误锁为未知写；挂载保存同样处理。静态搭建表单不伪造完整输入占用，正式Run才有实际计量。隔离Echo草稿不支持挂载/预算/并发/Schema时明确拒绝，不能以Mock试跑通过冒充正式执行验收。

已有入口复用准入：工作台与A2A已知并发冲突形成REJECTED_NO_EFFECT/AGENT_CONCURRENCY_LIMIT，拒绝非本人/过期revision ACK并允许本人核对收口；SDK Python/Web同步识别。隔离合成评测首项拒绝须证明无Child/Run等残留；已有子项后拒绝为STOPPED_PARTIAL，保留真实证据/拒绝项并重验后本人ACK，不自动补跑、不显示全批绿色质量。未知异常继续EXECUTING。此处仅修既有入口约束接线，不代表⑤正式评测体系完成。

## 可复验步骤

1. 在`/manage/builder?agent=...&version=...`打开草稿，第二步配置并发、上下文分区及严格输出Schema；非法原文应阻止下一步/保存，修正后显式保存。已发布源复制到新版本，原快照不变。
2. `/manage/releases`显式核对开发评测标记并发布本机合成版本；真实模型仍须上一批不可变版本/原子协议，不能回退可变别名。
3. 创建正式合成Run：匹配Schema时completed；字段不匹配时failed且无无效正文；system分区限额1时failed且无model.request。
4. `/manage/debug`或`/manage/runs`读取同Run与实际输入分区，核对Schema摘要、通过/工具轮/取消/拦截和预算拒绝；旧/缺失事件保持未知。
5. 一个Run等待输入时再创建同Agent，新请求应并发拒绝；工作台拒绝回执须本人ACK后才可新写。原Run取消终态后再次显式创建可通过，不自动重试。

测试入口（复用已安装工具，无真实provider）：

```sh
PLAYWRIGHT_MODULE=/Users/mahansen/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/index.mjs \
node scripts/verify_s12_browser.mjs --r2-execution
```

该命令临时启动Console/Runtime/JWT与本机HTTP原子模型替身，结束清理，不是长期预览服务。`strict-output-pass.png`已目视核对，结果区排版可读；原型39项完整视觉与交互总复核未在本批替代。

## 验证记录

最终机器结果见`../evidence/r2-execution-20261106/acceptance.json`。

| 验证层 | 最终结果 | 证据（本批目录） |
|---|---|---|
| Runtime全量 | 1298通过、10环境跳过、0失败、36 warnings | runtime-full-final-v2.log |
| Console全量 | 585通过、0失败、1 warning | console-full-final.log |
| Web单元/SDK例 | Console+Portal563通过，SDK例5通过（总568） | web-unit-final-v2.log |
| SDK Python | 58通过 | sdk-python-final.log；contract-sdk-final.log |
| 浏览器 | 11/11通过 | browser-final-v2.log |
| 静态检查 | 9核心模块mypy、生产修改目标Ruff、双端类型检查/构建通过 | mypy-final-v2.log；ruff-final-v2.log；候选构建日志 |
| 冷启动 | Runtime0018、Console0010_agent_revision，CLI与init_db均通过 | candidate-reproduction-final.json |
| 固定候选 | 19文件核心393通过、2 MySQL环境跳过；164第一方模块全来自候选、工作区源逃逸0 | candidate-reproduction-final.json |

10项环境跳过不计作外部MySQL/真实模型等验收；既有弃用/合成路由重复Operation ID warning保留，不声称全仓mypy或全环境通过。已通过浏览器11/11：6条实际本机链（执行强约束2、资源/模型/计量1、旧R2核心3）与5条HTTP契约/页面（新增编辑交互3、Run页面2）。其中新增并发拒绝/本人ACK实际走SDK和后端，不以HTTP伪成功替代。

Console全量585通过，Web568总通过（Console/Portal563＋SDK例5），SDK Python58通过。独立Console坏配置67通过是Console全量子集，不累加；共享契约/OpenAPI/S7/SDK组合174通过2环境跳过，亦不与全量相加。新/核心9模块mypy及生产修改目标Ruff通过，不声称全仓mypy无历史问题。

## 固定候选与源码对应

- 实际分支main、HEAD `20b4d84ad37acd55d46c7335f8efe9bfb2366fd8`不变；本批未提交推送。
- `candidate-output-final.tar.gz/json`冻结1106文件；相对上批新增26、修改48、删除0。保留19历史desktop诊断文件原位但排除本批。
- archive SHA256：`5e30c88e3bf0b4517dcba6cda59dba03929aa44c3e2407780190a68010ff6afe`。
- manifest SHA256：`df21d4be14c78ca8ed273f3d4cf240fef1fcde759b92d8a6fa0e12a622f9d3aa`。
- 完整复现PASS：19核心393通过/2环境跳过、两端CLI/init_db、SDK及双端类型/构建；Python164模块与Vite模块图19/135/77无工作区源回退；build_skipped=false、source_hashes_unchanged=true、temporary_resources_removed=true。
- 三份动态交付文档PROJECT_STATUS.md、project-state.json和本报告明确排除代码归档，独立交付摘要入acceptance.json/delivery-source-manifest.json，避免报告与归档自指。其他静态设计/分轨报告、源码与测试均入包，冻结后未修改。
- 工作区浏览器对应同一候选源码；候选解压重跑核心HTTP和构建，不冒充候选内又跑浏览器。临时浏览器服务/Token和候选资源均已清理，无新长期后台服务。

复现命令（需已安装依赖，离线复用，不网络安装）：

```sh
.venv/bin/python scripts/verify_r2_candidate.py \
  --archive docs/evidence/r2-execution-20261106/candidate-output-final.tar.gz \
  --manifest docs/evidence/r2-execution-20261106/candidate-output-final.json \
  --dependencies-root /Users/mahansen/Work/ai-platform/ai-capability-platform \
  --output-report /tmp/r2-execution-candidate-recheck.json
```

## 失败与整改保留

- 首个定向命令把共享预算测试路径写成packages/contract/tests，实际在runtime/tests，未执行测试；修正后组合109通过，失败日志保留。
- 首次浏览器受沙箱禁止loopback bind；使用获准本机临时服务后发现Playwright未在repo安装，显式复用已有安装路径。未网络安装依赖。
- 首轮可运行浏览器两失败均为新测试步骤误判：复制已发布快照须先填写新版本才能前进；非法输入会阻止第四步，因此应验证仍停第二步而非查找未出现的保存按钮。修测试，保留冻结原版本/非法输入不写入断言。第二轮11/11。
- 扩展工作台ACK链首次点击后未等待请求返回就发送取消，按现有写锁得到WORKBENCH_LOCKED；改为核对ACK响应acknowledged=true与权威ledger active=null，再继续，最终11/11。
- 独立审查发现context_metering/null和max_input_tokens/null会沿用无限额，改为显式存在则拒绝；Console67项验证保存不落库、更新不覆盖、历史坏快照发布不推Runtime。挂载422路径也修复。
- 迁移新增0018后两条旧全量测试仍断言0017；保留失败日志，更新期待并新增guard/policy主键/非空/索引/升级降级检查，S7文件19通过2环境跳过。最终全量另外重跑，不以修改期待掩盖真实迁移失败。
- 首次Web单元因测试编译器仅解析双引号相对import失败；扩为单双引号，保留真实模块依赖及挂载保存422回归，最终568通过。
- 初始mypy一处可选dict索引错误修正；初始Ruff长行修正。初始SDK构建使用错误Vite --root选项，改以包目录执行相同构建器通过。类型生成Python已完成但pnpm启动卡住，停止本次子进程，脚本改用同一已安装Node生成器离线直调，完整再生通过；未绕过类型检查。
- 隔离评测专项首次夹具额外config违反原精确准入、灰度0%未白名单导致两失败；改用同Agent另一有限版本及本人白名单真实争用，不放宽原授权/精确快照检查。

所有失败日志原位保留，最终证据文件使用新名字，不覆盖为成功。

## 保留缺口

R2仍未整体完成：⑤正式Run显式授权/脱敏固化、版本化评测集和统一发布质量证据；⑥Console39项完整视觉/权限/异常总复核；共享工件后端/异节点大工件恢复，原生/媒体/provider精确输入与费用、正式组织身份及生产调度/留存继续保留。Console维持16有界/23部分，181项编号与原始HTML摘要不变。真实业务、付费模型、正式通知、生产部署和提交推送均未执行。工作区候选不是远端CI或已合并交付。
