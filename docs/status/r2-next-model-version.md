# R2下一小批：模型版本发布约束（2026-11-05）

本工作包提供支撑R2发布可信性的最小版本契约，不启动完整R5，不调用真实/付费模型，不部署新网关。父agent统一集成、固定候选和组合验收；本报告只列本分轨事实。

## 交付

1. 新真实模型发布（dev也不豁免）必须有明确`config.model_versions`。每个主模型及llm摘要模型分别保存`{schema_version:1,alias,provider_model,provider_version,deployment_id,route_sha256}`。Runtime fresh重验可信网关的原子能力和当前版本，不能以稳定alias/日期命名或用户自报ID代替。`PUBLISH_CHECK_MODEL_ALIAS=false`也不能绕过此新闸门。
2. 网关`/model/info`唯一匹配部署必须声明并实际实现`atomic-model-version-v1`协议。Runtime请求不再发可变alias，而是明确deployment_id + route摘要请求头，强制禁止全部回退；请求层阻止覆盖路由和未验证gateway选项。chat与stream共用约束，摘要调用也受同一Run作用域约束。请求前再次fresh检查；检查/完成间变更由网关原子捕获不可变部署，不能重新解析alias。撤销、路由漂移、能力缺失、网关不可用均失败关闭。
3. `services/model-gateway/version_contract.py`提供本机验证用的最小原子guard：deployment ID不可复用为不同版本/路由参数；完整路由参数序列化为不可变值参与hash；准入锁内核验并捕获该值；撤销不复活。仅内存注册与捕获，不转发真实模型，不新建平台服务。
4. **当前原生LiteLLM配置未实现该原子协议，因此新正式真实模型发布会被拒绝。** 未给现有config.yaml贴上假的immutable标签。需要将等价原子准入适配到实际网关，才能进行后续真实网关验收。非LiteLLM真实Harness未验证完整原子请求路径，也拒绝新正式发布。
5. 新增只读`GET /admin/model-versions/{alias}`给出当前可执行锁，不披露key或路由配置原文；`GET /admin/model-version-inventory`限当前租户≤200条，标明完整性和`legacy_unverified/locked_not_revalidated/invalid_lock/not_applicable`，不将静态锁存在当作fresh验证。
6. 不回填或改写历史快照。旧真实模型缺锁执行默认拒绝，仅显式`RUNTIME_ALLOW_LEGACY_MODEL_VERSION=1`且dev可保留旧兼容profile，仍标unverified；prod不允许。Mock无真实模型调试保持合理默认。旧真实模型发布重验同样不能把缺锁记录升级成可信证据，应建立新版本。

## 父agent挂载与共享变更

本分轨已在admin.py的模型检查片段挂`validate_publish`、冻结`model_resolved`（仅新成功发布）和审计版本投影；未新增DB迁移。admin其余资源/上下文入口由父agent整合。

执行接口：`plan=await model_versions.verify_execution(agent,cfg=runner.settings)`，`with model_versions.execution_scope(plan)`包住整个Drive；捕获`ModelVersionError.code=MODEL_VERSION_UNVERIFIED`并失败收尾。LLMClient在请求层复验并执行原子pin，scope覆盖主模型和摘要，不依赖父agent逐轮拼header。`request_evidence(alias)`给MODEL_REQUEST提供非秘密的准备版本投影，legacy不会升级为verified。runner挂载和最终全局证据由父agent负责。

## 本机实测

- `.venv/bin/python -m pytest services/runtime/tests/test_r2_model_versions.py services/runtime/tests/test_llm_client.py -q`：**37 passed**，1既有Starlette弃用warning。新专项覆盖dev正式缺锁拒绝/有效锁成功、Mock兼容、原生/假协议/歧义元数据拒绝、chat和stream版本请求、路由漂移零模型调用、检查与准入竞态仍使用原部署、准入撤销零效果/不重试、ID与完整路由参数不可变、摘要缺锁/路由覆盖/未知回退选项拒绝、旧dev显式兼容/prod拒绝、历史盘点不改写、scope清理。
- 模型及既有harness/并行/上下文压缩/数据分级/安全组合：**91 passed，2 skipped**（原有真实付费模型live联调默认跳过），1既有warning。准确命令和输出见`docs/evidence/r2-next-model-version-20261105/model-regression.log`。此计数包含上一条，不相加计算覆盖率。
- 旧正向发布夹具已增加真实原子guard与显式pin，completion携带pin时实际核验，未开启全局legacy绕过。原public请求回退断言改为更严格的正式版本锁禁回退，原数据等级mask断言保留。
- 初次组合87通过/2跳过/1失败为context新payload缺少旧truncated字段；由上下文分轨补兼容`truncated:[]/input_mutated:false`后，旧历史不截断断言原样通过，未弱化该断言。保留初次日志。
- 3源码模块mypy通过，目标源码与测试Ruff/format通过，git diff --check通过。共享admin.py由父agent最终静态检查；其余分轨源码/全量/浏览器不在本报告计数内。

## 验收映射及剩余差异

关联`console.agents.02`、`console.release.01–05`、`model.version`：本次补版本可信性前置契约，不将Console39项或完整模型治理工作台标为完成。正确验收步骤是读取可信pin→显式保存同一config→发布重验→运行使用原子部署→修改gateway alias/路由→后续调用拒绝或竞态仍捕获原版本；未知或不支持协议不可显示绿色。

剩余：实际LiteLLM原子准入适配/凭据与厂商不可变版本保证、正式环境验收、完整模型版本管理页面和跨域质量报告。当前只证明本机合成协议的版本与路由绑定，不声称厂商权重已被检验、不把HTTP替身当作真实供应商联通。

部署独立ID基础可参照[LiteLLM路由文档](https://docs.litellm.ai/docs/routing)；本项目额外要求原子hash核验，不从原生部署ID存在推断该更强保证。源码子集摘要在同证据目录`source-manifest.json`；共享入口与父agent最终源码摘要以本批统一候选为准。
