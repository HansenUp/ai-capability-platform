# G：Console未知写结果与作用域修复

日期：2026-11-06。范围：console.agents.07、console.builder.05、console.release.01/02/03/04/05的有界P1修复；不升级39项总体状态。

## 实现

- AgentLifecycle在保存/发布/灰度/回滚/范围变更发出前登记本页未收口意向，写请求异常后锁住所有后续写入并移除原确认按钮，不能直接重投；只读核对仅GET。只有当前服务端状态与原意向一致才提供显式结束操作，不能以版本存在/不存在代替一致性。该读回只证明当前状态符合意向，不证明历史恰好执行一次。
- 写响应已确认成功但后续列表刷新失败单独提示；不会把刷新失败变成可再次提交原变更。
- 配置结构检查绑定身份generation及选中版本对象，切换身份/版本/编辑草稿清空检查，迟到响应不会污染新作用域。
- Lifecycle草稿编辑/复制/导入增加未保存态和路由/关闭离开保护；未知写结果也提示离开核对。
- Builder只读核对后提供打开服务端版本的显式链接，保留当前编辑；读取不到版本仍保持未知锁，不把缺失当作未写入证明。

## 文件所有权

- apps/console-web/src/views/AgentLifecycle.vue
- apps/console-web/src/views/AgentBuilder.vue
- apps/console-web/src/lifecycle-receipt.ts
- apps/console-web/tests/r2-quality-console.test.mjs
- apps/console-web/tests/browser/r2-quality-console.test.mjs

## 定向验证

已执行：

```sh
apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json
node --test apps/console-web/tests/r2-quality-console.test.mjs apps/console-web/tests/builder-options.test.mjs apps/console-web/tests/agent-config.test.mjs
```

结果：类型检查通过；15个node用例通过（包含3个新增状态读回负例用例）。首次vue-tsc发现模板不能直接使用URLSearchParams，已移入computed并复验通过。pnpm包装命令无输出等待，已停止本任务进程，直接使用现有vue-tsc，无下载。

已编写但本角色未执行：3个浏览器用例（发布断响应不重投、旧身份结构响应丢弃、草稿保存断响应及缺失仍锁定）。由主agent统一运行，不在此声称通过。

## 保留限制

未知锁为页面内存状态，离开后须按提示核对服务端与审计；不新增跨页面持久命令账本，也不提供自动重试。当前观察不匹配时继续锁定，不能靠按钮将未知判为失败。发布草稿双区完整视觉、390px/无障碍和39项全量验收仍待集中浏览器与后续收口；本角色未生成视觉证据。未改共享入口、后端、SDK、原型总清单或其他角色文件。
