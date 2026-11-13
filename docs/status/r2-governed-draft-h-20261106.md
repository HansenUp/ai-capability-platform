# H：受控草稿主线独立真实页面验收

最终新增真实 UI **3/3 通过，50.78 秒**，无跳过；日志 `docs/evidence/r2-governed-draft-20261106/h-mainline-final.log`。只新增主线浏览器测试并修正旧测试确认文案，无业务代码修改。

测试文件 `apps/console-web/tests/browser/r2-governed-draft-mainline-ui.test.mjs`。全部业务动作通过可见产品页面：Builder 保存、模型读取/显式绑定、草稿登记/执行/ACK、输入/续跑/取消、另一人员审批、固化/冻结、0%候选、回归/报告与100%放量。测试没有 page.request、HTTP route mock、后台 API/数据库代办业务；仅记录响应的路径/方法/状态，未从隐藏响应读取业务内容或令牌。

## 实际出口

|主线|已验证行为|本次实例|
|---|---|---|
|独立本地生成|Builder显式固定模型，无RAG的未发布草稿真实生成；人工可判断“请原样输出：春天。”实际回答含春天；展示实际MODEL_REQUEST模型/新推理证据及Token；首次发布前显式固化/冻结，再0%正式候选、实际新子Run回归、1/1/1参考一致报告、Console权威重验、持久100%|源`run_0165a4fc18164e06bb34`；数据集`6ebfa57e-c877-4af7-a570-31a1630bdc7b`；报告`quality:69255dad-55da-4eda-9b25-913a7bbb9b26`|
|合成交互|显式profile首次input-required不当完成，先ACK命令回执；读取原Run待办→提交schema兼容回答→同Run显式续跑一次→completed且回答可见；另一个等待输入Run经页面取消为canceled|完成`run_dd2f7ef95c2446c5be20`；取消`run_caad1b59db14479ca379`|
|受控合成写|显式选择ticket.close_batch与T-SYNTHETIC参数；审批前tool.executed为0，Alice ACK后Bob可见影响预演并显式批准/ACK；Alice填写原登记ID恢复后原Run续跑，tool.executed恰为1；另一Run经Bob显式拒绝后failed且tool.executed为0|批准`run_545d76e22aaf48138c54`；拒绝`run_40bade626df446008162`|

根证据 `governed-{generation,interactive,write}-ui.json` 保存对应可见阶段及HTTP状态；`shots/governed-*` 保存输出、固化/冻结、报告、发布、交互完成/取消及写完成/拒绝截图。最终源码测试运行期间无热更新（夹具日志中两次热更新均发生在本轮开始前）。独立生成参考报告明确“只证明与冻结reference一致”，不能称事实正确率；没有检索不造引用。交互/写工具当前不能作为质量发布证明，页面明确保留此边界。

## 失败保留与修复复验

- 首次沙箱启动拒绝loopback bind，`h-fixture.log`保留，未启动业务服务。按已授权本地验收使用受审查的本机执行启动。
- 第一次本机夹具因新dispatcher将历史合成初始化命名一并拒绝，导致旧Run预演worker异常；`h-fixture-retry.log`保留。父已移除夹具全局namespace守卫，新draft profile仍由真实broker按当前Agent严格校验。修后新夹具正常。
- 真实UI首轮1通过/2失败，`h-mainline-initial.log`及`h-initial/`原始JSON/截图保留。交互失败发现实际前端watch缺陷：父inspect刷新同一attempt对象会清空待输入prompt，F改稳定attempt_id/token key并定向页面复验；最终同场景通过。
- 首轮写工具已批准，测试返回页面时未填写已ACK登记ID，空恢复按钮正确禁用。测试现从离开前可见“原登记 ID”记录并显式填写后只读恢复；没有放宽产品锁或自动恢复。最终同场景通过。
- 旧 `r2-isolated-quality-mainline-ui.test.mjs` 仅同步新确认checkbox文案，不变旧业务断言；父最终组合重放旧12与新3。

## 验收边界和清理

超时、未知写人工对账、权限撤销后禁止输入/审批/续跑、并发恢复和篡改，在C/G及父后端专项验证；**本H真实页面3项未逐一实跑这些分支**，不将API或mock页面契约算成真实UI覆盖。合成写只有本地broker operation/result效果，不是业务工单持久变更；合成交互/写调度不是LLM自主规划。

H自有浏览器上下文和engine已关闭。临时夹具已SIGINT清理：Runtime62261、Console62273、Vite62321均ECONNREFUSED；metadata、合成token文件、私有SQLite工作目录及Vite缓存全部移除，证据`h-cleanup.json`为PASS。保留已有模型和验收证据，无提交推送、生产或真实业务操作。父将另启新环境做最终组合/固定候选验收；本报告不声称完整R2或181原型全量完成。
