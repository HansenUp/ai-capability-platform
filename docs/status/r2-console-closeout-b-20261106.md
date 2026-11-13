# B：Agent列表与四步搭建收口

日期：2026-11-06。当前阶段：实现与作者定向检查完成；浏览器和最终视觉由主agent集中验证。

## 范围与已识别问题

- 唯一应用文件：Agents.vue、AgentBuilder.vue；保留已有未知写锁、资源版本与当前主体授权、Schema/分区预算、扩展配置。
- Agent列表目前把读取失败、真实空集合、筛选空集合合并为空态；loading/failure仍可显示零计数，缺少明确只读重试和清筛选出口。
- Agent列表排序/筛选不统一收敛页码；只读角色缺少明确说明，页面新建/编辑入口仍按通用入口展示。
- Builder已有禁写角色判断与表单禁用，但缺少清楚的只读/加载失败/正在读取语义；目录授权失败不应显示为无能力。
- 视觉层级与390px布局须以本批真实截图确认后修改，不能根据上批截图宣称当前视觉已验。

## 条目边界

console.agents.01可改善真实列表/筛选/分页/空失败状态；趋势/错误率无可信来源，保留缺口。agents.02–06与builder.01–05继续复用现有模型/资源/权限/预算契约；没有正式组织树或厂商版本证明时不补假UI成功。保存范围仍是意向，正式发布走独立生命周期页面。


## 本批截图与实现

已使用view_image打开并核验主agent本批截图：02-agents-desktop-before.png、03-builder-before.png（docs/evidence/r2-console-closeout-20261106/shots/）。截图为真实前端收到后端不可达500的错误态，不是正常业务数据证据。可见问题：Agent列表失败后仍显示“共0个Agent”，Builder失败后仍显示“已与页面基线同步”；本批分别移除这些误导。

- Agent列表把读取中、拒绝、超时/不可用、真实空、筛选空分别呈现；错误不回显任意服务器内容，不保留旧列表/选择，不展示伪零计数。错误提供显式只读重新读取；筛选空可清除筛选。分页随筛选/排序收敛。USER/未知角色不出现新建和编辑管理入口，读取仍由服务端最终授权，未宣称USER可读。
- 只读列表请求15秒超时，卸载/过期代际丢弃响应；身份仍显式应用，不自动切换或写入。
- Builder加载失败保持loaded=false、预览明确未取得可编辑配置、禁写，错误可显式重新读取；读取15秒、保存45秒截止，保存超时沿用未知写锁和只读核对，不盲重投。目录读取中加status语义，能力/资源拒绝继续保持未核验。
- 列表表格容器可键盘聚焦横向滚动，表格有caption；局部换行、焦点、移动步骤/按钮布局保持现有原型设计语言，不新增指标或绘制资产。正常状态截图与390px实际结果尚待集中浏览器，不由CSS自证。

## 逐条证据边界

| 条目 | 本批推进 | 保留差异 |
|---|---|---|
| console.agents.01 | 列表状态/过滤/页码/只读重试与权限入口 | 调用趋势/错误率无来源；批次仍独立生命周期页面 |
| console.agents.02 | 保存旧人设/红线契约，失败禁写 | 未扩充新后端语义 |
| console.agents.03 | 保留当前主体目录/版本资源绑定和拒绝语义 | 完整知识平台/连接器未实现 |
| console.agents.04 | 保留模型别名/版本引用 | 真实厂商版本证明与漂移UI仍缺 |
| console.agents.05 | 显式工作身份及业务Owner/管理ACL区别 | 完整组织树/IdP仍缺 |
| console.agents.06 | 保留预算/并发/超时配置及非法值阻断 | 物理provider并发/MySQL竞争未验 |
| console.builder.01 | 基础信息加载失败/禁写与当前权限提示 | 组织树仍缺 |
| console.builder.02 | 保留模板/Schema/红线；未读取预览不冒充保存状态 | 原生隐藏循环限制保留 |
| console.builder.03 | 目录加载status、未知/拒绝不伪空 | 不在静态表单伪造实际Token占用 |
| console.builder.04 | 发布范围仍只保存意向 | 同屏正式发布/组织树非本批完成 |
| console.builder.05 | 表单状态/加载、焦点、窄屏局部布局及保存未知锁保留 | 真实视觉结果待主agent截图 |

## 作者验证与交接

- `apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json`：通过。
- `node --test apps/console-web/tests/agent-list-state.test.mjs apps/console-web/tests/builder-options.test.mjs`：17通过（5新增契约边界＋12既有Builder保留语义）。
- 新集中浏览器文件：`tests/browser/r2-console-builder-closeout.test.mjs`，4项：403/USER不伪零和不显示管理入口；504/真实空区别；筛选页码/键盘/390px；Builder拒绝禁写/显式恢复/390px。作者未运行浏览器，不声明通过。

唯一应用改动Agents.vue、AgentBuilder.vue；新增agent-list-state.ts及专属测试/报告。未改共享CSS/App/router/console-client/后端；保留全部已有未提交实现。最终39项状态与证据由主agent统一更新，不将本批几个交互改善当完整R2完成。


## 集中legacy兼容失败与修复

主agent集中浏览器发现3项B相关旧用例失败，作者已定位并修复/更新，未删除断言：

1. Builder本地Skill引用结构错误被新增通用读取错误映射吞掉：本批回归，新增AgentConfigurationError受控类型，仅允许应用硬编码的source/tools/skills/redlines结构诊断显示；服务器/网络任意原文仍不显示。保持禁写和不静默覆盖。
2. 保存断连后只读核对用例等待旧“当前无可见”文案；当前已有等义且更明确的“继续保持写入锁”。更新用例等待当前安全说明，并再次断言保存禁用及writes仍为1，不放宽未知重投保护。
3. 只读预检用例仍期待“未发布草稿隔离执行尚未实现”，与已实现有界Mock事实不符；改断言“本预检不执行草稿”和“隔离草稿仅支持受限Mock”，保留请求集合、原配置不变与draft状态断言。并非列表选择回归。

修复后作者定向18单元通过（6新状态/结构边界＋12既有Builder）；vue-tsc通过。集中浏览器仍由主agent复验，未自行另开服务。
