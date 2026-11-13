# E：四步搭建授权目录与配置语义修复

日期：2026-11-05。范围：R1 C1 / R2四步搭建。用户已授权多agent；本任务只修改分配的前端和测试文件。

## 实现

- 移除从其他Agent配置汇总可选工具的做法，改为显式查询C任务的真实授权目录API。绑定当前用户、租户、Agent、版本、搜索词；只接受allow/require_approval，拒绝不匹配来源/范围或伪称完整目录。
- 新Agent先填写令牌和搜索词，再显式“保存底稿后读取授权目录”；浏览、输入或下一步均不自动保存、发布或创建Run。已保存版本仅GET读取。
- 目录令牌只在本页内存，切换Agent/版本/身份时清空；查询/令牌改变清空结果并中止旧请求；来源失败不补空成功、不自动重试。用户标识须与Runtime验签回执一致，不能用ops管理头配alice令牌。
- 已有工具/Skill引用保留但明确“当前查询未核验”；不再把Skill上架清单当逐主体授权目录。独立知识/数据集挂载仍未实现，不模拟完成。
- 修复R0发现P1：元信息/提示词变更不再把缺省tools写成[]，不再强制core_tool_limit=20。按对应结构化字段的真实变化合并，保留缺省语义、自定义较小上限、Skill扩展、红线扩展及其他配置。高级JSON修改先校验同步，非法字段阻止保存。
- 未知保存结果保留原请求目标，后续只读对账不因用户改写Agent ID而错误核对另一个目标。

## 测试结果

- `node --test apps/console-web/tests/capability-catalog.test.mjs`：24 passed，0 failed。覆盖身份/版本/查询绑定、allow/require_approval、拒绝deny与假完整目录、重复条目、部分/降级查询、P1缺省tools与limit=7、显式空列表、红线/Skill扩展和非法字段。
- `./apps/console-web/node_modules/.bin/vue-tsc --noEmit -p apps/console-web/tsconfig.json`：通过。
- `node --check apps/console-web/tests/browser/prototype-builder-catalog.test.mjs`：通过。
- `git diff --check -- apps/console-web/src/views/AgentBuilder.vue`：通过。
- 交付4组浏览器契约专项给主agent统一执行，子agent未重复启动浏览器：真实页面保存缺省tools/limit=7；显式目录读取/拒绝/查询清空/令牌不落存储；新Agent显式底稿；移除工具为显式[]且Skill扩展保持。浏览器目录响应是HTTP替身，不宣称已连接真实Gateway；后端真实路由逻辑由C任务定向测试覆盖。

## 主agent集成注意

旧prototype-alignment测试不能继续把另一个Agent配置中的echo作为无令牌的已授权checkbox。基础保存测试应在本页高级JSON中显式配置echo；目录功能用本任务独立专项。已有引用应按“当前查询未核验”文本或移除引用按钮核对，不能继续期待来源不明的已授权checkbox。

## 仍有差异

本次是工具授权搜索子集与四步交互接入；不等于完整统一目录、逐主体Skill授权、知识挂载、全上下文计量或草稿调试。目录只读结果不是后续执行授权，发布/Runtime仍重新验证。无提交推送、真实业务/模型/生产部署。

## 源码摘要

- `apps/console-web/src/views/AgentBuilder.vue`：`aaf824d722172cbf2a490f3ad5d98e68ec9111d32d9de8bebec46bdeeb7e2936`
- `apps/console-web/src/capability-catalog.ts`：`e8da95c7b631f3585c5cb3631c921bc38f32dcdf3d58095929a5d5e0901e7e85`
- `apps/console-web/tests/capability-catalog.test.mjs`：`7dd0e28cbc7292286e259c203115ed6750ee9b287a9e4f3e14b1b15f0ed0fc01`
- `apps/console-web/tests/browser/prototype-builder-catalog.test.mjs`：`377809b22d95d0de6827fc22ecb61c09dcb6ce4a27acd2f7f4874cb22b0193eb`
