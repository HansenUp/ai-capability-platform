# R2⑤质量链契约 v1

状态：2026-11-06冻结给本批实现；受主agent共享类型落地复核。范围为本地合成验证，非生产验收。关联：console.debug.05、console.release.01/05、Console39项复核。本文不声明已实现。

## 现有实现与复用边界

`api/isolated_datasets.py`与`api/isolated_evaluations.py`为fixture-only独立Base，明确`publish_eligible=False`，保持不变。复用其设计中的来源绑定、幂等、完整分母和部分执行语义，不挂为正式路由、不转换历史fixture证据。

`console_api/eval_gate.py`已有Langfuse可信重算及开发flag；新链不能借flag取得正式资格。`api/messages.py:run_reader`允许审批人和管理员读取，读取权不等于固化权。新链按当前主体自己的Run和私有数据集执行，额外重验Agent入口授权；不以admin角色替代本人确认。

复用正式Run创建/准入、取消、审批、事件账本和审计。候选通过现有0%＋评测主体白名单预发布获得不可变执行快照，再回归并申请放量，不静默发布候选、不新建审批状态机。

## 公共约定

主agent独占`runtime/quality/common.py`、共享类型、路由接线与迁移。作者在代码中复用，不自行复制摘要或授权实现。

- `digest(value)`：UTF-8、sort_keys、紧凑JSON、ensure_ascii=False、allow_nan=False，再SHA256；以主agent现有common.py签名为准。
- `config_digest(agent)`：严格沿用Console `_config_digest`与Runtime snapshot-digest的四字段：`system_prompt,model_alias,harness,config`。不含status、eval引用、灰度和DB revision。
- `authorize_agent(session, principal, agent_id, version=None)`：tenant内Agent存在＋`agent_access.allowed`；捕获和数据集操作均调用。身份只由`current_principal`导出。
- `owned(session, model, id, principal)`：同tenant且owner subject相等，否则404；不暴露他人ID、条数、摘要或拒绝细节。
- `agent_binding(agent)`：`tenant_id,agent_id,agent_version,config_digest`。另记录`harness_version,model_resolved,skills_digest,skills_lock,tools_schema_version,retrieval_config`的执行快照摘要`snapshot_digest`；缺少当前适配器要求的可信pin时拒绝，model-free合成适配器按原模型规则处理。
- DB revision用于当前修改CAS，不作为长期报告唯一身份；revision变化但配置/执行摘要未变不会仅因发布灰度变化让评测失效。配置或模型/技能/资源不可变摘要改变必失效。Console与Runtime revision不是同一版本空间，不能直接相等比较。
- 全部请求extra=forbid，ID/文本/条数有上限，禁止bool冒充整数；写操作UUID `request_id`，同tenant＋subject＋操作＋request_id唯一；同键不同规范化payload为409，相同返回既有结果。无原始内容的请求摘要写审计，token不持久化。
- 所有成功/失败响应`Cache-Control:no-store`；422只返回固定错误，不回显原文；403用于已知本人的当前授权不足，跨对象404；409用于CAS/绑定/状态不符；503用于证据源或受限策略不可用。

## B：正式Run显式固化

所有API前缀`/v1/quality`，身份为Runtime用户身份，不接受body传tenant/subject。

`POST /captures/preview`：`{run_id, fields:["input","output"], expected_last_seq}`。仅本人、completed、public、纯文本、来源完整且无附件/检索/工具敏感流的Run；当前Agent授权及输入fingerprint/事件1..last_seq重验。未知数据级别默认拒绝，不能由客户端声明public。

响应：`{run_id,preview_digest,source_digest,source_last_seq,redaction_policy_version,fields,input,expected_output,warnings}`。预览不写capture记录，不把原始文本另存；清洗后仍无法满足受限策略时拒绝。清洗仅有限公开文本模式，不能声称通用DLP已完成。字段选择必须包含input；output为预期答案候选，仅显式选择时返回。保留字段之外的thinking、工具参数、凭据、附件正文不返回。

`POST /captures`：`{request_id,run_id,fields,expected_last_seq,preview_digest,consent:true}`。服务端重新读取并计算同一预览，不能信任客户端回传清洗文本、等级或source_digest；重验权限、来源、终态和policy。preview_digest必须绑定主体、租户、Run、fields、source_digest、policy及清洗结果。成功返回`{capture_id,agent_id,source_run_id,source_digest,preview_digest,input,expected_output,redaction_policy_version,created_at}`。同键重试仍须授权，但已固化数据不因源后续缺失被重新生成；返回原回执。不得持久化原始输入/输出副本，审计不含文本。

capture不可编辑；后续C只能引用本人同Agent的capture。共享样例、复杂密级、附件、任意业务秘密检测保留缺口。

## C：版本化数据集

`POST /datasets`：`{request_id,agent_id,name,capture_ids}`；返回DatasetView。`GET /datasets?agent_id=...`只列本人；`GET /datasets/{dataset_id}`只读本人。

`PUT /datasets/{dataset_id}`：`{request_id,expected_revision,name,capture_ids}`，仅draft可改，CAS后revision+1。`POST /datasets/{dataset_id}/freeze`：`{request_id,expected_revision}`，冻结非空、去重、1..100个本人同Agent capture，返回不可变摘要。

DatasetView：`{dataset_id,agent_id,owner,state:"draft"|"frozen",revision,name,capture_ids,dataset_digest,created_at}`，draft digest为null。冻结摘要绑定schema_version、tenant、owner、agent、按稳定顺序的case_id/capture_digest/input/expected_output、评分规则版本；冻结后编辑拒绝，只能新建数据集，不能覆盖旧版本。数据集不绑定候选agent_version，以便比较不同候选。

仅本人私有，不提供任意owner/member写入；完整成员权限产品能力明确保留。

## D：正式回归

`POST /regressions`：`{request_id,dataset_id,agent_id,agent_version,expected_config_digest,consent:true}`。冻结dataset、owner/current Agent授权、精确候选版本可执行白名单、当前配置/执行摘要与服务端规则全部验证；不允许调用方上传评分。首批限制只读/model-free本机合成可验证执行配置；有高风险副作用或无法证明隔离的输入拒绝，不用新幂等键绕过UNKNOWN。

返回RegressionView：`{regression_id,status,revision,binding,children,summary,created_at}`。`binding`含tenant/owner/agent/version/config_digest/snapshot_digest/dataset_id/dataset_revision/dataset_digest/evaluator_version/policy_digest。`children`为`[{case_id,run_id,state,verdict,reasons}]`，不公开原始事件内容。

`GET /regressions/{id}`仅观察和读取可信账本，不创建/重投子Run。`POST /regressions/{id}/cancel`为本人显式请求，取消前后复用正式Run取消语义；不把请求等同已经停机或副作用回滚。

持久化父记录及每个case唯一子记录，预留run_id先落账再派发；明确启动claim与状态CAS；跨服务/异常启动无法证明未派发时保留UNKNOWN，不自动再派。重启后只读核对已存在子Run，不能重新调用模型。首项准入拒绝且无子项证据时REJECTED_NO_EFFECT；已有子项则STOPPED_PARTIAL。所有完成才COMPLETED；取消CANCEL_REQUESTED→CANCELLED或STOPPED_PARTIAL；未知UNKNOWN；不可验证绝不标通过。

evaluator版本首批为固定确定性文本规则：仅对完成、连续事件、绑定一致、最终文本可验证的子Run评分；明确与清洗后的expected_output做精确比较。expected_output缺失的case不能取得发布资格。相同冻结数据集和evaluator可比较候选，不声称语义质量评分/通用红线检测已完成。

## E：报告与闸门

`GET /regressions/{id}/report`：只读本人，服务端按权威表/Run/事件重算。`{report_id,source:"runtime-quality-v1",regression_id,binding,status,selected_count,verified_count,passed_count,pass_rate,publish_eligible,reasons,policy,checked_at}`。report_id为稳定引用`quality:<regression_id>`，不是客户端自造报告。所有case分母固定，not_verifiable不排除，证据不全pass_rate=null，publish_eligible=false。

仅完整COMPLETED、全部子Run绑定唯一且不复用、事件完整、规则版本合法、达到服务端min_items/min_pass_rate、当前摘要/权限仍一致时可通过；阈值不能由客户端降低。不满足规范/红线等尚未实现机器项时如实列缺项，不用文本精确匹配宣称全部质量安全合格。

新增formal质量模式：formal无quality引用拒绝。任何模式遇到`quality:`均强制正式重算，不因flag模式信任eval_passed。生产启动仍保留既有langfuse约束，本批不声明formal生产模式已验。

Console新`quality_gate`对`quality:`引用经可信Runtime管理摘要调用重算，先执行Console的assert_assigned，核对tenant、Agent/version/config_digest及执行绑定。新增`GET /admin/quality/reports/{regression_id}?tenant_id=...`供同tenant require_admin身份读取最小摘要，跨主体仅返回binding中的Agent/version/配置/执行/数据集摘要、规则/策略、计数及固定reasons，不返回owner、原始文本、来源Run、case或子Run标识。用户报告端点仍owner-only，管理摘要不扩展数据集/capture读取权。

发布与canary放量共用同一判定；Runtime直接管理发布在事务中重新验证权威持久证据，不能只收Console布尔值或客户端报告JSON。兼容flag/langfuse时保持原边界，但`quality:`失败不能回退到flag或布尔值。主agent负责现有eval_gate/admin接线，不放宽既有其他发布闸门。

0%＋明确白名单仍允许预发布评测；此状态不可对非白名单放量，不记正式质量通过。回滚仍按既有历史已发布快照语义，不能用新质量链绕过原回滚资格。两端提交非原子时409不代表远端回滚，继续只读核对。

## 持久化与交付

主agent按现有链新增一个Runtime迁移（当前0018之后），注册独立质量表；不复用isolated Base。建议表：QualityCapture、QualityDataset、QualityRegression、QualityRegressionChild、QualityOperation（幂等）；模型定义可放各作者模块，迁移及Base导入由主agent统一。

唯一约束必须含tenant+owner+操作+request_id，子项含regression_id+case_id且run_id唯一；dataset revision CAS；冻结和capture绑定不可变。原始凭据只在内存传递，绝不进JSON、审计、请求repr。

本契约冻结以主agent提供共享类型和迁移安排为执行入口；若实际签名须调整，由主agent一次同步B/C/D/E/F，禁止各自发明字段。定向负例清单见`r2-quality-contract-cases.json`，它是验收规格，不是执行通过证据。

新增正式Run在run.created写quality_source={protocol:"quality-source-v1",config_digest,snapshot_digest,agent_revision}；固化必须核对该权威事件与当前不可变快照，历史缺quality_source的Run拒绝，不从当前配置倒推历史。source agent_revision作为审计来源保留。

## 集成补充：响应丢失后的只读回执

未知写结果保留原request_id并锁定新写，不以404推断未生效：

- `GET /v1/quality/captures/by-request/{request_id}`：只读返回本人同租户确认回执，重验当前Agent授权。
- `GET /v1/quality/datasets/requests/{request_id}?action=create|edit|freeze`：只读返回本人幂等记录，重验该Agent授权。
- `GET /v1/quality/regressions/by-request/{request_id}`：只读返回本人已登记回归，绝不创建或重派子Run。

这些接口不扩大读取权限；跨主体或无记录均404。只读核对成功后显式确认方可结束前端未知锁；不能用新request_id绕过未知状态。请求回执只证明该操作记录，当前资源仍须读取最新状态。
