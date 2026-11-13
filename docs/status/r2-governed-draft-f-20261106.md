# F：本地模型与受控交互草稿产品接线

本角色只修改前端产品与专属测试，不修改后端、SDK、路由或共享CSS。Builder、DraftDebug、质量工作台均沿原产品页面接入。

- Builder step2新增“本地模型与受控草稿”。独立生成使用当前签名身份读取现有本地模型目录并固定manifest；交互显式配置平台输入；写工具须明确选择唯一ticket.close_batch，已有能力不被静默清空。三个模式互斥，既有RAG/Skill/辅助来源冲突要求用户显式处理。模型读取busy纳入Builder切步/保存锁，身份变化中止读取并清令牌与模型。
- 独立生成明确平台会话适配器与真实本地推理的区别；实际Run读取后展示真实模型与完整提示摘要。无检索不造引用，费用未知。
- 草稿首次挂起COMMITTED仅代表命令回执。用户先本人ACK释放原命令锁，再读取同一原Run待办、按schema提交回答、续跑一次、取消；异人审批沿原审批页面携带run链接。未知请求不自动重发，权威outcome_unknown禁止续跑。原Run绑定、执行租约与wake CAS由后端强制。
- 生命周期控件的待办读取发现实际watch缺陷：父精确回执刷新同一attempt对象导致新数组watch误认为身份切换，清空待输入prompt。改为稳定attempt_id/token身份键，原样回归通过。另撤权原本清空正确但子控件卸载导致错误提示消失，改在父页面明确提示授权丢失并清旧输入/输出/来源。
- 生成质量新增严格模型/完整提示/答案哈希与实际usage、新推理/offline证据解析；报告显示逐例reference精确一致与完整分母，不称事实正确或一般语义质量。权威quality_capture_supported=false的交互/写工具不展示固化入口，保留不支持说明，不能冒用旧只读scope。

## 验证

- 全Console Node单元 **710/710**：`docs/evidence/r2-governed-draft-20261106/f-web-unit-final.log`。
- 专属新HTTP mock页面3项 + 原真实隔离HTTP mock页面4项 **7/7**：`f-ui-page-verified.log`。分别验证ACK后同Run输入恢复、续跑丢响应仅观察/未知禁重投、撤权清数据且有明确出口；这些是页面契约，不能当作真实后端UI业务闭环，后者由H另验。
- Vue类型检查与Vite build通过：`f-vue-tsc-final.log`、`f-vite-build.log`；`git diff --check`通过。
- 首轮受限环境Chrome启动SIGABRT尚未进入页面，保留`f-ui-page-initial.log`；环境提升后暴露watch缺陷3fail/4pass保留`f-ui-page-final.log`，watch修复后撤权提示缺陷1fail/6pass保留`f-ui-page-accepted.log`；最终7/7原样通过。未删失败或改断言掩盖产品缺陷。

核心文件：`views/AgentBuilder.vue`、`views/DraftDebug.vue`、`draft-debug.ts`、`draft-debug-readiness.ts`、`quality-chain.ts`、`components/QualityWorkbench.vue`；新增`governed-draft.ts`与`GovernedDraftConfig.vue`、`DraftRunLifecycle.vue`、`LocalGenerationEvidence.vue`及专属测试。旧隔离页面的确认文案已同步显式本地合成范围。

只读复用H本地fixture用于HTTP mock契约，未写H的业务DB；自有浏览器全部关闭，未启动后端服务，未提交推送。真实UI、组合回归、固定候选与整体完成结论由父统一记录。F业务源码现已冻结，后续仅依父集成需要修复。
