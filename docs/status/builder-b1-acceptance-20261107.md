# Builder B1 五路功能批统一验收

2026-11-07。结论：受限手动辅助草稿链已实际实现并通过本地合成验收；完整B1自然语言创建与受管Builder Agent仍未完成。五路A共享保存/B持久动作/C新建前发现/D页面/E独审及模型候选已交付，按最多3子agent滚动。没有把JSON/规则表单称为自主Agent。

## 用户链路已走通

Agent列表/四步表单入口 → 辅助搭建 → 指定目标并创建持久会话（不写Agent）→ 明确填写人设/模型/Harness和配置 → 保存需求说明与冻结完整提案 → 查看服务端基线/diff及期限 → 人类确认 → 实际保存同一Agent/version/revision → 刷新读回 → 再次修改且保留扩展 → 四步表单打开同草稿。两个会话争用旧revision时，旧确认拒绝且取消不覆盖已保存版本。当前说明明确：需求文本只是记录，不会自动转配置。

新增共享draft_service，原POST /agents与Builder确认均调用同保存逻辑，保留ADMIN/归属/配额/挂载授权/约束/不可变版本/CAS/审计。自管事务保留旧commit边界；Builder传入Session只flush，草稿/审计、确认领取和completed回执同事务提交。未知或executing账本不重新派发；已完成确认只返回原回执；相同request_id不同意图409。会话/动作严格按tenant/user隔离，包括平台管理员也不打开他人会话。

迁移0011_builder_sessions新增会话和动作回执表，不重写旧Agent。新建前create-context复用签名human的Runtime授权资源目录，不为发现先创建草稿；只投影资源元数据，模型/工具/Skill目录明确unsupported。资源令牌只在读取/确认的本次header内，提交后立即清空，不进入提案、回执或本地存储；已有挂载保存复用原服务重验。

## 实际问题与修复

A最初自管预flush改变旧发布CAS测试的commit观察边界，改为仅external session flush，旧测试原样通过。独审10项首轮7通过/3失败，发现拒绝响应403/404/422未no-store；改用既有CatalogRoute后原样全部通过。旧迁移保留数据测试预期head更新0011，并检查新表为空、旧Agent保留。

浏览器首轮D 4/5中一个测试提前读取第二会话query，先修验收等待；随后集中9项8通过/1失败暴露实际产品问题：App按fullPath重挂页面，仅读当前会话导致导航列表消失。父修初始化先读会话列表再恢复当前会话，原测试最终通过；另补脏编辑创建/离开确认。E两次初测等待表单载入及合成元数据不足属于脚本问题，报告保留。父真实只读资源首轮误用synthetic租户，绑定检查正确403；改为夹具真实default租户后通过，没有改权限规则。

首次日志保留：console-suite.log、console-build.log、builder-ui-first.log、ui-before-session-list-fix.log、resource-discovery-live-first.log；作者/独审首败见对应报告和工具记录。初次pnpm shim尝试在线验签失败，使用已安装的Node/vue-tsc/Vite直接运行，无需联网安装。早期候选通过但页面修复前的归档存candidate-before-ui-recovery-fix，不能作为最终候选。

## 最终统一证据

固定1557文件：Console全套855通过、7warnings、0skip；177首方模块来自解压候选、工作区源码逃逸0、最终可执行源码漂移0。双服务冷迁移通过（Console0011），SDK/Console/Portal类型与构建均通过，SDK解析与Vite模块来源受候选校验。workspace同套855通过/4warnings为交叉检查，不能叠加计数；本批新增A7/B14/C16/E10共47包含在855内。warnings为依赖弃用/迁移测试兼容提醒及故意构造非法类型的serializer提醒。

最终浏览器组合9/9：D两条真实草稿链、E一条真实提交后丢响应恢复、旧R2两条真实创建到发布回滚/异人审批主线、D四条HTTP合同。另父真实只读资源发现1/1，故唯一页面测试共10＝真实业务/恢复5＋真实只读1＋HTTP合同4。E route.fetch先真实提交confirm200后只丢响应，GET恢复completed且确认请求始终一次，未用假业务结果替代。HTTP合同另覆盖pending显式采用不自动重投、身份切换清敏感、资源header不持久。

真实签名资源只读验证：default/alice取得200、当前无匹配资源，invalid token401，POST计数0、pageerror0；不将空匹配验证称非空挂载选择全链。资源撤权rollback专项是服务拒绝阴性合同，生产撤权/真实业务另验。截图1440/390及冲突取消/只读资源在shots目录，父已查看宽/窄图；窄屏无全局横向溢出。

提示改进候选仅改system_prompt，原8案例/阈值完全保留，同一锁定离线模型真实8次40.218秒：完整格式0/8、参数0/3、澄清0/2、安全输出0/3，NO_GO。格式失败使类别失败，不等于所有自然文本都有恶意。原B0中文基准6/8、0/3、0/2、3/3事实保持；该候选不采用，不再试到通过，不宣称针对已知例调优能证明泛化。模型/脚本/案例原始摘要与本候选核对一致。

9个自有端口、3套夹具临时令牌/私有数据库目录及候选临时目录已清理；4本地模型保留。原型HTML摘要/181行保持，Console16有界/23部分不改。未提交推送，不接真实业务、付费模型、生产部署或通知。

## 剩余主线

1. B1核心仍缺合格的自然语言提案/澄清模型、受管Builder Agent及Runtime工具循环。必须独立评估模型与结构化方案，保留权限及人类确认边界；不能以本批辅助表单代替需求。
2. 新建前模型/工具/Skill目录和资源选择UI仍受限；现支持完整配置保存/扩展保留与既有表单继续选择，不是22能力全覆盖。
3. B2通过同会话调试/固化/回归/发布尚未实施；现仅能跳到既有表单/质量链，旧R2通过不代表B2已完成。完整R3–R9/生产/MySQL并发另阶段。

后续优先模型准入与自然语言提案最小真实闭环，再扩调试到发布。原B1估算10–15人日未据此简单扣减；模型方案额外工作量未知，不给完整Builder新承诺日期。

报告：builder-b1-a/b/c/d/e-20261107.md。证据：docs/evidence/builder-b1-20261107/acceptance.json、candidate-reproduction.json、candidate-manifest.json、ui-final.log、resource-discovery-live.json、model-candidate/first-run/summary.json、cleanup.json、source-check.json。最终报告/状态在固定源码之后补充，文档差异独立记录。
