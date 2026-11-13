# R2 草稿调试与搭建前端实现

本任务仅修改独占的前端文件与此报告，未修改App/router/Chat/AgentLifecycle/后端共享入口，未提交推送、真实接入或部署。主agent负责路由、Console可信桥接、签名临时环境和集中浏览器验收。

## 已实现

- 草稿调试台：已保存草稿选择与摘要、真实用户身份核对、仅内存令牌、权威账本恢复后才允许登记。登记/执行/取消/ACK/租约对账/样例固化分别显式确认；丢响应保持未知，只读恢复原登记，不自动重投。
- 独立mock-only/non-formal-Run视图，源版本和快照绑定；只读事件与真实SSE持久事件跟随，不自动重连，不输出无来源thinking。输出、工具事件、真实usage与耗时；费用明确非真实账单。
- 本人已完成且ACK的样例显式固化为私有合成样例，非共享评测/正式发布证明。
- 四步搭建：显式人设模板和输出要求写入提示词；后者不伪称强制JSON Schema。新增已有Runtime的context.compaction/history_budget_tokens、budget.max_total_tokens/max_wall_s/max_rounds表单，保留未编辑扩展、缺省tools和自定义core_tool_limit。
- 灰度比例与白名单仅保存为release_intent，正式发布仍独立确认。Agent级并发未有契约，页面明确引导节点控制，不写无效字段。

## 验证

- node --test apps/console-web/tests/draft-debug.test.mjs apps/console-web/tests/builder-options.test.mjs：28 passed。
- vue-tsc --noEmit -p apps/console-web/tsconfig.json：最终通过。较早一次遇到共享router指向尚未落盘LifecycleBatches.vue，随后父agent完成文件后原命令通过，未修改router或降低检查。
- 两个新增浏览器文件语法检查、UTF-8/零null字节、git diff --check通过。
- r2-draft-debug-ui.test.mjs提供3组HTTP契约替身页面测试，覆盖登记/显式执行/SSE/ACK/私有固化、丢响应只读恢复、未执行取消；r2-builder-options-ui.test.mjs提供1组模板/预算/灰度意向真实页面保存断言。未单独启动浏览器，集中执行结果由主agent补充，不能把本报告当作已通过浏览器。

## 保留边界

调试实际执行由新后端现有MockHarness完成，不调用真实源模型。提示词输出要求不等于Schema验证。序列化UTF-8字节不等于上下文Token占用；完整上下文区块计量仍需后端证据。私有合成样例不自动加入共享正式评测数据集。

## 文件摘要

- `apps/console-web/src/views/DraftDebug.vue`: `ed58554b696d25df74071bb75fba1758c3eb2814b4c052644a5c6fbeb9b4d861`
- `apps/console-web/src/draft-debug.ts`: `2d5a7af0a1b6c173d6f7f5466b9bb7a0154eef8fc7f0d72d85849c8f16a5e4ac`
- `apps/console-web/src/views/AgentBuilder.vue`: `71ab4d49d73742e9835e6e555217290b176e239c51aa930aea340f25dd1be63a`
- `apps/console-web/src/builder-options.ts`: `f94ffb9414e1b753f50f80cac01cf1decc3e6d8122dac1da44402aca0d4c97f6`
- `apps/console-web/tests/draft-debug.test.mjs`: `6766222d70f39a24ce1bf1202e8547f25dd04e679f9aac5a660dafa516f43821`
- `apps/console-web/tests/builder-options.test.mjs`: `be259742ea39d2f9ff3ceb3482a29061e405b0960fbc58b0342f10456b94b376`
- `apps/console-web/tests/browser/r2-draft-debug-ui.test.mjs`: `eac2f41e03ea2f42a0d91a797fa490046712705b4571ba6cba2334fd0580b95b`
- `apps/console-web/tests/browser/r2-builder-options-ui.test.mjs`: `583fa9380a7c8fe52d8ce1b6578e303942eb01c6486bc73e5b07faf2df1178bc`
