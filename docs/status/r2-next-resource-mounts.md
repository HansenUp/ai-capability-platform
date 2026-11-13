# R2下一小批：知识/数据授权挂载

状态：最小本机合成资源挂载契约与Builder接线已实现，定向后端31通过（Runtime18＋Console13）、Web helper14通过；新模块mypy/Ruff和Console vue-tsc通过。浏览器两项已编写并交主agent集中验收，未把尚未执行的浏览器或共享接线算作本报告通过。

## 原型与范围

对应console.agents.03、console.builder.03和console.debug相关资源消费/上下文来源；保留原型四步、工具/Skill及原配置，不把工具列表当独立知识/数据挂载。资源版本/内容由本机签名平台管理员通过显式synthetic:true创建；这是支撑当前闭环的最小本机持久授权源，不是完整R3知识索引、上传切分、连接器或生产权限平台。

## 固定契约

`config.resource_mounts=[{kind:knowledge|dataset,resource_id,version,sha256}]`，最多8条，不允许重复或未知字段；未设置该键的旧Agent不请求资源身份源、不被本机开关影响。

Runtime `0016`新增`t_resource_version`：租户/kind/id/version唯一，版本内容和摘要不可更新，发布引用不自动跟随latest。内容摘要包含kind/id/version/content；知识为文本，数据集为标准JSON object/array（拒绝NaN/Infinity）。内容单版本最多32768字符/64KiB。ACL（subjects/groups/roles）与active状态独立可变，默认空ACL拒绝；平台管理员角色不自动授消费许可。

接口：`POST /admin/resource-versions`创建冻结版本；`PUT /admin/resource-versions/{kind}/{resource_id}/{version}/access`显式授权/撤权；`GET /v1/resources/catalog?kind&limit<=20`读取当前human可用metadata；`POST /v1/resources/validate {mounts}`校验确切引用。

仅`RUNTIME_RESOURCE_MOUNTS=1`＋dev＋SQLite＋强制用户JWT可用；签名主体必须为当前终端human，不能以Client Credentials、开发头、篡造roles/groups替代。每次解析重读当前ACL/active及实际内容SHA。目录只投影metadata、最多扫描200版本/返回20条，始终complete:false；不把空匹配推断成资源全局不存在。

helper `resolve_mounts(config,principal)->ResolvedMounts(content,resources)`：content为确切JSON framing后的资源正文，作为不可信参考材料注入实际模型system；resources只含绑定元数据及固定internal数据级别。内容与摘要不一致、撤权、跨租户、身份过期或来源不可用都必须在模型调用前拒绝。共享接线由主agent在Runtime发布、首次执行、每轮请求前调用，并把该真实content归入retrieval计量，而非统计metadata。

Console `resource_mounts.validate_config(config,op,request)`按原始human JWT验签绑定Console操作者，向Runtime校验同一组引用，再返回仅内存令牌供发布重验；不替换服务账号、不保存令牌。目录桥绑定可见Agent已保存摘要，读取后摘要变化即拒绝，去除正文/ACL等上游额外字段。

## 前端步骤

打开已保存草稿的“能力配置” → 填当前用户访问令牌 → “读取授权知识与数据版本” → 选择确切知识/数据版本 → “发布范围” → 显式保存。选择不发写请求；非空挂载保存把用户令牌仅置于`X-AI-User-Token`，不入payload/localStorage/sessionStorage。现有扩展配置及默认tools语义保留；已绑定引用显示当前未核验，不自动删除。切换身份/令牌/Agent或来源拒绝会清旧目录，未知写结果沿用原只读对账。

## 定向验证

- `pytest services/runtime/tests/test_r2_resource_mounts.py services/console-api/tests/test_r2_console_resource_mounts.py -q`：31通过；RSA/JWKS签名、不可变版本、新版本、租户隔离、subjects/groups/roles、管理员不绕消费ACL、service拒绝、逐次撤权与内容篡改、实际dataset正文消费、审计不含内容、显式synthetic与标准JSON。
- `node --test apps/console-web/tests/resource-mounts.test.mjs`：14通过；身份/摘要/版本/来源严格解析、未知字段拒绝、配置保留、无令牌零写、令牌仅header。
- 两新Python模块mypy、5个新增Python文件Ruff/format通过；Console vue-tsc通过。
- 浏览器`r2-resource-mounts.test.mjs`两项：选择→显式保存及撤权清目录；由主agent集中运行，不由子agent重复全仓/fixture。

证据：`docs/evidence/r2-next-resource-mounts-20261105/`。Runtime/Console API本模块测试为真实临时SQLite和签名身份；Console上游使用HTTP契约替身。实际“选择→保存→发布→Run”完整组合由主agent统一验收后再记录。

## 明确保留差异

本批无真实业务连接器、知识上传/切分/检索索引、多租户生产存储或完整R3资源管理页；仅全量引用内容的有界挂载，不声称RAG查询。默认不开本机profile。资源批量发布缺终端human授权需拒绝，不能偷偷以服务账号放行；旧草稿隔离Mock调试若不支持挂载必须明确拒绝而非忽略。旧配置未被静默补写，新迁移及共享入口/SDK/全局清单由主agent整合。未提交、推送、真实业务接入、付费模型或生产部署。


## 2026-11-06追加：独立真实入口与接线验收

新增`services/runtime/tests/test_r2_resource_execution.py`，实际Runtime主app HTTP创建资源/草稿并发布、POST异步Run、真实持久Worker/runner、真实MockHarness（只记录原始SessionSpec与turn次数，不替换resolve/执行），RSA/JWKS/临时DB全链路。12项全部通过，日志`execution-http-runner-20261106.log`。

已验：运行消费确切旧版本正文（新版本存在也不跟随）、retrieval计量含实际注入内容、账本无资源正文；发布后撤权/存储SHA异常在model.request/run_turn前拒绝；会话打开后令牌过期在下次模型请求前拒绝；服务发布缺human令牌、过期/跨租户human和错误摘要拒绝；无JWT/服务Run不能消费；working中断Run的resume对当前ACL重新验证，允许时仍消费同一固定版本；首轮真实终止事件边界撤权后第二次model.request和run_turn均未发生。

首轮本专项11通过/1失败原因是测试故障注入位置：Runner遇真实DoneEvent会break并aclose生成器，`yield DoneEvent`之后的回调未被消费。将真实HTTP撤权提交移到交付该DoneEvent之前，新增“回调恰好1次”和“撤权后本人目录为空”断言；保留Run failed、恰好1条model.request和1次run_turn强断言，未修改生产逻辑或削弱断言。

### 独立上下文接线审查

已只读审查metering.py、assembler.py、runner上下文调用链：system_parts必须精确拼接实际system，否则unknown；tools采用实际完整OpenAI转换Schema，reasoning和工具参数不漏；内联/渐进Skill实际正文与引用分开，native内部上下文和媒体Token为unknown，受约束profile在调用前拒绝；隐式默认thinking摘要为truncate，显式LLM摘要/压缩在约束profile中先拒绝，没有发现这些路径绕过预算的阻塞问题。

独立审查发现、现已修复的P1：`_message_partitions`根据消息形状中的assistant tool_use归属工具正文，但初始API输入允许客户端提供assistant/tool消息，没有真实工具事件来源。最小复现用伪造knowledge.search call配32000字符tool正文，history估算49、retrieval10686、total10752；只设置history上限100时错误放行。总预算仍计全输入，不受该问题影响；但history分区预算可绕过、来源标签失真。建议用真实EventLog TOOL_REQUESTED构建call_id/name来源映射，所有外部初始tool历史保守归history。主agent授权后已按真实事件来源修复，具体证据与剩余边界见下节，不把先前未修复日志算作最终通过。


## 2026-11-06最终来源修复与受影响回归

已修复两条分区预算来源问题：

1. 外部初始assistant/tool消息不能冒充检索或Skill正文。`invariant.rebuild_messages(...,sources=[])`用真实TOOL_REQUESTED/TOOL_RESULT及结果dict对象身份生成逐消息来源；初始消息、压缩摘要、孤儿/迟声明工具结果默认history，同call_id碰撞不继承。并行batch排序与压缩保留真实结果对象来源，不改变消息形态或哈希不变量。
2. 知识/数据/Skill结果外置后，经`read_artifact`读回的正文保持原分区。只有同Run、此前真实TOOL_RESULT.output_ref的合法32hex引用建立lineage；支持完整artifact://和工具既有bare32输入。用户消息中的ref、工具正文伪造output_ref字段、跨Run、畸形/未知引用、读取请求之后才出现的output_ref均不被追认。该修复只保留计量来源，不增加共享工件存储、恢复或执行能力。

`metering.measure_request(...,message_sources=...)`默认外部消息全history，仅接受可信重放向量且长度/角色/分区必须匹配；OpenAI转换合并assistant时按一对一tool结果顺序保留来源。Root在原invariant.check通过后重建sources，再统一measure/enforce，避免无来源时提前把真实retrieval误算history；受约束native/media的早期未知拒绝继续保留。

最终受影响专项：来源28项＋原上下文33项＋真实资源入口12项＋既有并行/压缩14项，合计**87通过、0失败**，1条既有弃用warning（12.53秒）。新来源测试包括真实API伪造history超限时0model.request/0run_turn、真实knowledge.search两轮来源、批次乱序/压缩、相同call_id碰撞和artifact来源/预算拒绝。mypy两个核心模块、Ruff和5文件format通过。最终日志`context-lineage-final-20261106.log`。

资源令牌过期专项另修正了测试时钟竞态：旧1秒整数exp可能在Worker admission前到期，测试会走既有续凭据input-required。现令牌初始有效5秒，真实open_session明确等待至exp+150ms，再验证下次请求前failed且无model.request/run_turn；未降低断言或修改生产到期规则。

修复后的代码由主agent集中复核与候选回归；上轮全Runtime结果属于pre-lineage源码，不能直接套用于本次补丁。完整生产/真实模型与跨节点共享工件恢复仍未验收。


## 2026-11-06追加：历史安全合成夹具兼容

独占检查`test_s5_publish_gate.py`、`test_s5_security.py`、`test_s5_taint.py`、`test_s9_publish.py`，定向组合**46通过、0失败**（9.31秒，1条既有弃用warning）。原完整回归中部分409来自新增未知Harness版本闸门先行拒绝，掩盖旧测试目标的tier/高风险白名单/污点等语义。

仅将明确没有模型调用的`_CapsOnly`、污点测试`ScriptedHarness`、`_L0Harness`显式继承MockHarness；保留原capabilities/tier、脚本产出、会话/中断/委托代码，未放松原断言或生产未知Harness拒绝。`test_s5_security.py`本身无需修改，复用由上下文agent明确改为Mock子类的`test_runner_stop_reasons.ScriptedHarness`。

`valid_hooks_config_publishes`中的主适配器虽无模型，但显式`thinking_summary.mode=llm`仍属于模型出口；该测试新增summary模型固定PinFixture及真实版本manifest HTTP替身，保留发布成功断言并新增只读取`/model/info`的验证。没有把真实SDK/stdio伪装成Mock，没有开启全局legacy开关，也没有因主Mock而跳过真实摘要模型pin。其余真实适配器路径继续由主agent按可验证出口约束处理。

代码改动仅3个测试文件，另1文件只读复验。日志`legacy-security-fixtures-20261106.log`，Ruff/format/diff通过。此46项与来源87项属于不同定向范围，不替代主agent最后的完整Runtime回归。
