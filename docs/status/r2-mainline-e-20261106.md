# E：正式Run到质量报告的产品操作衔接

2026-11-06。作者实现/定向检查完成，浏览器由主agent集中运行；本报告不宣称UI整链已验。

## 主线阻断与交付

此前质量页需手填来源末事件序号、候选配置指纹，且报告缺回交发布入口。现在Evaluations只接收run/agent/version/last_seq有界资源提示，URL不接收令牌或内容；身份仍须用户显式应用。点击“读取来源Run信息”通过当前Bearer读取真实/v1/runs/{id}并要求精确Run、completed、安全末序号，再填Agent/版本/末序号；真正capture的本人、公开纯文本与快照资格仍由服务端重验。

冻结数据集后，“读取候选版本信息”调用F的当前主体只读context API，严格绑定Agent/版本/状态/两个SHA及灰度整数，取得配置指纹，不需要用户从开发工具或脚本找hash。候选变化、错绑定及失败读取撤销旧报告与metadata资格；401/403/404清旧私密数据与读取身份。手填高级指纹仍兼容，但明确为待后端验证声明，不能取得前端额外发布资格。

真实报告必须仍与当前Agent/候选配置/冻结数据集/回归ID完全匹配且publish_eligible，才显示“返回发布并核验质量引用”。链接只带agent/version/quality_ref；接收发布页仍显式重验，不自动发布、回归或放量。

## 未知写入与身份边界

修复原clear()会在重新应用身份时丢pending的绕过：未决写跨身份保留不透明锁，新身份不显示原请求标识；读取原回执仍由当前身份服务端授权，404不当作无效果，不重发写。route leave/update在未决或忙时拦截，不能靠换路由重建清锁。所有旧capture/dataset/regression控件标签与手动流程保留。

## 文件

- QualityWorkbench.vue、Evaluations.vue
- 新quality-flow.ts（有界query提示、精确Run/context解析、发布引用导航）
- 新quality-flow.test.mjs与browser/r2-mainline-quality.test.mjs

## 验证

11项定向Node通过（新4项helper＋既有7项quality-chain）。Console vue-tsc通过。浏览器文件语法通过，4项新browser待主agent集中运行：显式来源/候选读取、错版本/撤权、跨身份未知锁及路由、报告返回发布绑定且不自动写。

作者未启动服务、未跑全仓、未改后端/SDK/Chat/Run/Lifecycle/全局清单，未提交推送。真实整链出口、错误后恢复及最终截图由主agent统一验收；不将HTTP契约页面等同真实业务或生产证明。
