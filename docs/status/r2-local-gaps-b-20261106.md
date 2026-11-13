# B：上下文预算配置滑杆与数值编辑

日期：2026-11-06。对应console.agents.06、console.builder.03；仅本地合成环境。实现已交付，浏览器和最终截图待主agent集中验收，不据CSS自证视觉通过。

## 实现及所有权

主agent确认后仅修改ExecutionConstraints.vue，新增BudgetEditor.vue、budget-editor.ts和B专属单元/浏览器测试；未改AgentConfig.vue、AgentBuilder.vue、后端、SDK或总清单。复用原组件的context_metering/limits/execution_limits、整数校验及父级保存禁写，未另建预算协议。

总输入与七个分区增加精确Token滑杆和数值双向编辑，滑杆可键盘调整，数值保留1..2000000整数精度。未配置不自动填默认上限；先显式填写数值才启用对应滑杆，清空明确移除该项上限。显示当前配置上限及未配置/非法原值语义，窄屏将数值和滑杆堆叠。

非法数值原文仍由父组件保存并阻断下一步/保存；任何现有错误期间禁用滑杆，不能借滑杆或其他字段绕过。null显示为null而非留空；context_metering或limits为null/数组等不兼容容器时禁用结构化预算写入，须先在高级JSON显式修正。未知字段与其他扩展保持原值并保留原校验阻断。严格Schema的null也显示原文，而非伪空。

## 原型差异与边界

已阅读原型Console高级区：原型使用0..60、步长5的百分比份额并要求总计100%。现有真实服务端协议为七分区独立Token上限和独立总上限，而不是预留份额；本批保留其真实协议，采用Token整数滑杆，不将分区合计伪装成100%配额，也不添加不存在的总和限制。页面明确本处是配置上限，非实时上下文占用；实际请求的计量和拒绝由Runtime及执行证据页提供。没有真实provider/隐藏输入精确计量、MySQL竞争或物理并发验收，不将两项完整要求升级完成。

## 作者验证

- node --test apps/console-web/tests/budget-editor.test.mjs apps/console-web/tests/execution-constraints.test.mjs：9通过、0失败；覆盖未配置与null、错误原文禁滑杆、整数端点、容器结构及现有跨字段错误保持。
- Console工作目录node node_modules/vue-tsc/bin/vue-tsc.js --noEmit：通过。
- r2-local-gaps-budget.test.mjs：node --check通过；4条浏览器场景由主agent集中执行，作者未启动服务/浏览器。
- 首次类型命令从仓库根访问node_modules/vue-tsc失败（实际依赖位于apps/console-web/node_modules），改正确工作目录通过；不是类型检查失败，不作已运行browser证据。

## 集中浏览器入口

新增apps/console-web/tests/browser/r2-local-gaps-budget.test.mjs：

1. 总预算滑杆键盘20000→20001、分区数值/滑杆双向、未配置不生成约束、明确移除分区、单次保存精确配置并保留扩展。
2. 1e2非法原文跨步骤/跨字段仍保留，保存禁用且滑杆不可绕过；人工修正才解除。
3. null预算容器不被并发更新归一化，高级JSON仍为null，无写入。
4. null数值显示原文；未知预算字段即使修数值仍阻断，390px页面宽度断言。

可同时复跑既有r2-execution-constraints-ui.test.mjs验证精确七分区保存、非法Schema跨步骤保持及高级JSON同步。HTTP mock场景仅证明页面与请求契约，不等同真实Runtime预算执行。最终正常/错误截图和本轮结果由主agent回填。
