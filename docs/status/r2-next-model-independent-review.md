# R2模型版本约束独立审查（2026-11-06）

结论：审查期间发现5项需要修复/澄清的问题，主agent已完成对应生产代码修复。Runtime模型定向组合 **33通过**，Console发布一致性独立专项 **4通过**；两次命令均0失败、各1既有Starlette弃用warning。在本次本机合成契约范围内，未留下已确认未修复的阻断项。不据此宣称真实模型网关/供应商部署已完成。

审查人与模型实现作者分离：本审查由上下文契约子agent执行，生产修复由主agent完成；本审查只读模型/网关/runner源码，并依主agent追加授权新增独立测试，未改生产源码。标准Python只读获得实际明文，未解密文件、覆盖密文或改变安全策略。

## 发现、修复与复验

### 1. P1：模型计划ContextVar跨生成器yield泄漏（已修复）

初始 `runner.drive` 在整个 `async for ... yield` 外包 `model_versions.execution_scope`。消费者收到事件后仍持有该Run计划；若另一Task继续或关闭生成器，`ContextVar.reset(token)` 抛“created in a different Context”，或不同Run/开发调用继承错误计划。标准库最小复现确认 consumer_context_leaked=True，跨Task aclose触发ValueError。

现 `services/runtime/src/runtime/loop/runner.py:382–398` 只在每次 `anext(driving)` 和 `driving.aclose()` 内设置计划，向消费者yield在scope外。没有采用吞掉reset异常的方式。`test_r2_model_scope.py` 使用actual runner.drive、verify_execution、execution_scope、pinned_request，仅将模型体替换为无网络spy：消费者不泄漏、跨Task关闭、跨Task下一轮继承正确pin且恢复caller原计划、两并发Run部署/hash不串用均通过。

检查 `resource_context.py:15–30` 是每次消费重新验签/解析的无状态函数，没有跨yield的资源ContextVar token；本次未发现同类资源scope异常。原生适配器创建的后台Task仍需按现有interrupt协议结束，本报告不把scope回归当作所有子进程生命周期证明。

### 2. P1：未知Harness被误判为无模型（已修复）

初始 `MODEL_HARNESSES` 集合不含stdio/自定义名称；不在集合且无pins就返回not_applicable。直接只读调用复现：`validate_publish(harness='stdio'/'custom-native', alias='mutable-stable', config={})` 均得到not_applicable。用户可选择的外部引擎不是因为名字未知就能证明没有模型出口。

现 `model_versions.py:88–106` `_model_path` 只豁免受信registry中实际MockHarness实例（包含本机合成Mock子类）；litellm有受检pin路径，其余未知/原生出口在支持原子pin前拒绝新正式发布。`validate_publish:109–125`、`verify_execution:128–145`和`inventory_status:204–212`同一语义。独立测试分别覆盖stdio及未知原生，发布/运行拒绝、盘点保持legacy_unverified、不改历史配置。

兼容影响是明确且必要的：未接可信pin出口的旧stdio/插件不能当成已验证模型版本。只允许显式dev legacy标签化运行，不在prod启用，也不以全局legacy开关掩盖测试。合成自定义Harness需由受信本机fixture明确注册模型免费实例；不能让Agent配置自报model_free绕过。

### 3. P1：发布校验与草稿提交缺少快照CAS（已修复）

初始admin发布先读draft，再等待多个模型/资源网关校验，直到末尾才提交published；另一草稿upsert可在等待期间修改config/model_alias。publisher原会话可能只提交status等dirty字段，最终发布的是未验证的新配置。执行侧failclosed也不能补救“已验证确切快照”的发布证据。

现 `state/db.py:123–124` 为AgentVersion增加SQLAlchemy `version_id_col=revision`；`0017_agent_revision.py` 在0016后增加revision并为旧行补1，不改历史config、alias或模型证据。`main.py:82–85` 将StaleDataError映射为409，冲突需重新读取和校验。

`test_r2_publish_revision.py` 独立使用真实管理API、签名管理员JWT、临时SQLite、线程并发：

- 暂停发布校验，另一请求分别修改config、model_alias、两者；恢复发布必须409，保持draft及新配置/revision2。
- 草稿请求已读旧行并暂停commit，另一请求先成功发布；迟到保存必须409，published内容与revision2不被覆盖。

模型源校验仅在明确的async等待边界使用受控替身，本测试不替代模型版本来源专项；ORM/CAS、事务提交、JWT和API错误路径没有被绕过。四例全部通过。

### 4. P2：参考网关可将明显可变provider标签标为immutable（已修复，仍有外部信任边界）

初始reference register接受 `provider/model-latest` 与 `provider_version='latest'`，随即返回immutable=true；ModelPin仅做字符串长度校验。直接只读复现确认该组合被接受。

现 `model_versions.py:42–47` 与 `version_contract.py:57–61` 拒绝latest/stable/default/current/rolling/main/master/production等明显可变标签。独立覆盖provider version及provider model标签，ModelPin与reference registry均拒绝。

这只是必要的语义拒绝，正则不能证明真实供应商权重不可变。最终仍依赖受信网关对具体部署/供应商版本的真实实现与证明。当前模块明确是本机参考guard，不是已部署代理，不应将任意网关自称支持协议直接当成生产认证。


### 5. P1：Console发布/保存仍可能在Runtime同步期间提交不同快照（已修复；非跨服务事务）

Console的 `with_for_update` 在SQLite不提供行锁，原 `AgentVersion` 没有CAS。它在评测/资源校验和Runtime同步期间允许另一个保存修改同版本，随后可能把新config标为已发布，而Runtime收到的只是旧冻结配置。Runtime端revision不能保护另一个数据库的Console状态。

现 `services/console-api/src/console_api/db.py:93–94` 使用revision/version_id_col；`migrations/versions/0010_agent_revision.py` 接0009_recovery_drills，仅为旧行补revision1，不静默改写历史内容。`console_api/main.py:94–100` 将StaleDataError返回409，文案明确Runtime可能已接受先前快照，必须只读核对两端并新建版本，而非声称远端已回滚。

新增 `test_r2_console_publish_revision.py` 四例，使用actual Console.main API、实际归属/ORM/提交和现有FakeRuntime：

- Runtime快照同步await期间，另一HTTP请求分别保存config、model_alias、两者。发布均409，Console保持新draft/revision2；FakeRuntime只收到旧冻结内容及publish调用，没有以新配置冒充已校验结果。冲突没有虚假的Console agent.publish审计，409提示包含Runtime与读取核对语义。前三例未替换配额或权限helper，未归属用户保存仍403。
- 已读draft的迟到保存，在另一次发布提交后被CAS拒绝409；published原配置/revision2不变。该第四例**仅在该测试局部**将quota helper替换为只读断言：本租户目标Agent已经存在，保存不消耗新增配额。原因是实际quota upsert会提前持有SQLite数据库写锁，从而串行化所选择的交错；本例隔离CAS机制，不声称覆盖配额或MySQL行锁。save/publish真实路由、归属检查、ORM与全局409 handler均未替换。

最初第四例遇到上述SQLite database locked，保留失败日志，未据此削弱生产quota或吞锁异常。按主agent明确授权隔离无关quota串行锁后四项通过。

此修复只保证Console不把未校验的新配置标为published。Runtime可能已接受旧快照；跨服务发布账本、补偿/对账产品闭环仍需后续处理，不能将本例宣传为原子发布/原子回滚。

## 其余审查覆盖

- 新发布即使dev或关闭旧alias登记检查，真实模型仍要求显式pin；Mock不冒充模型冻结。
- current_pin/version_manifest使用新鲜未缓存清单；同别名多部署、缺协议、缺id、非法hash、网关不可用均拒绝，不复用usage alias诊断缓存。
- pinned_request强制deployment_id、route_sha256及协议header，并清空fallback/context_window_fallbacks；不允许api_base等未验证路由字段。LLMClient.chat/stream_chat均把pin header传入真正POST，重试仍使用同一不可变部署请求；有输出后的流式不重试。
- reference AtomicModelRoutes持锁捕获不可变FrozenDeployment，不能原地覆盖部署id；check与POST之间别名变化不能改为另一个实际部署。withdraw在admission前拒绝且不调用provider；capture后已开始的请求不被悄悄换路由。
- summary alias在发布时纳入独立pin；compaction和Hook模型请求通过同一LLM client从有效Run scope继承计划，缺pin拒绝。上下文约束profile另明确禁止未经计量的辅助LLM，两项约束不可互相替代。
- 历史盘点只读，不回填模型证据；dev legacy需显式开关且输出legacy_unverified，prod不接受。
- request/manifest投影不返回API key/provider_route原文。reference route JSON只用于摘要绑定且repr隐藏，生产实现仍需完成密钥/供应商连接管理。

## 验证命令与证据

`.venv/bin/python -m pytest services/runtime/tests/test_r2_model_versions.py services/runtime/tests/test_r2_model_scope.py services/runtime/tests/test_r2_publish_revision.py -q`

Runtime最终 **33 passed / 1既有warning / 2.17s**：作者原20例＋独立scope/未知Harness/可变标签9例＋实际并发CAS4例。

追加Console命令：`.venv/bin/python -m pytest services/console-api/tests/test_r2_console_publish_revision.py -q`，**4 passed / 1既有warning / 1.22s**。目标测试Ruff/格式通过。没有运行全仓测试、真实模型或生产服务；组合回归、迁移冷启动、OpenAPI/SDK与最终候选摘要由集成人统一完成。

证据：`docs/evidence/r2-next-model-independent-review-20261106/targeted-final.log`、`cas-and-scope-8.log`、`console-cas-final.log`、`console-cas-initial-lock.log`、`source-manifest.json`。源码行号对应本次审查快照，后续修改需重新核对。此前开发态标签/路由是合成替身；本报告不等价于真实供应商版本、生产高可用或所有网络/重试窗口验收。
