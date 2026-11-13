# Model Gateway（LiteLLM Proxy）

统一模型出口：OpenAI / Anthropic 兼容端点、虚拟 Key、预算与配额、Fallback、Prompt Cache 透传、版本别名。

- `config.yaml`：保留既有开发别名配置。别名及日期命名本身不证明不可变版本；本批起新正式真实模型发布要求下面的原子版本契约。
- 启动：`docker compose -f deploy/compose-dev/docker-compose.yml up litellm`（端口 4000）。
- 对账：`reconcile.py`（S3 工作包）每日拉取 spend 表按部门 / Agent 出账。


## R2最小模型版本发布约束

Runtime对所有新发布的真实模型（包括dev环境）要求显式`config.model_versions`，不能只声明`default-chat`或日期别名。Mock调试无需真实模型锁。主模型及所有llm摘要模型分别绑定`{schema_version:1,alias,provider_model,provider_version,deployment_id,route_sha256}`。锁由可信网关fresh `/model/info`读取，不由用户自报即可生效；同别名多个部署、缺字段、非原子能力、路由变化或网关不可用都拒绝。

`/model/info`的唯一匹配行必须有`model_info.id`，以及`model_info.platform_version`中的`protocol:"atomic-model-version-v1"`、`immutable:true`、`deployment_id`、`provider_version`、`route_sha256`。这些字段是网关实际实现的能力契约，不是给现有配置补几个标签就获得的保证。

完成请求必须以`model=deployment_id`、`X-Model-Version-Pin: route_sha256`和`X-Model-Version-Protocol: atomic-model-version-v1`送入网关，强制`disable_fallbacks:true`、空fallback链。网关须在同一准入步骤核验pin并捕获不可变的provider版本及完整路由参数；不得稍后重新解析可变alias，不得接受请求覆盖api_base/api_key/provider等路由参数。部署ID不可原地更换内容，撤销后的部署不得复活；路由变更需要新ID和新版本锁。

**当前仓库的原生LiteLLM配置没有声明或实现此原子协议，所以新正式真实模型发布会被安全拒绝。** `version_contract.py`是本机合成验证使用的最小原子guard参考实现，只有内存版本注册/捕获，没有新建网关服务、不转发真实模型请求、不部署。实际LiteLLM适配必须接入等价原子准入逻辑后才能宣称支持；不能仅在`model_info`增加元数据绕过约束。

旧已发布快照只读盘点为`legacy_unverified`，不回填、不重写。缺锁执行默认拒绝；仅明确`RUNTIME_ALLOW_LEGACY_MODEL_VERSION=1`且`RUNTIME_ENV=dev`可运行旧兼容profile，状态仍不成为已验证版本。prod始终拒绝缺锁。非LiteLLM的真实模型Harness目前没有经过验证的原子请求路径，也拒绝新正式发布，避免旁路。

基础依据：[LiteLLM路由文档](https://docs.litellm.ai/docs/routing)说明部署具有独立ID；本项目的原子hash核验契约比仅指定ID更严格，不把原生ID存在推断为完整不可变能力。没有对任何厂商权重内容作无法验证的保证。
