# E 模型固定版本配置

2026-11-06。对应console.agents.04；本地实现交付，浏览器与视觉待主agent集中验证。

## 产品与契约

新增ModelVersionConfig.vue及model-version-config.ts，按现有Runtime ModelPin契约提供主/辅助模型别名、厂商模型、不可变版本、部署标识、路由SHA256及格式版本摘要。别名绑定精确匹配，至多16条，长度/部署字符/小写SHA256及latest/stable等可变标签规则与后端形状一致。schema_version缺省沿用后端1，不重写已有原文。

这是声明编辑器：不请求模型或网关、不证明可信部署锁定；保存草稿后，发布与运行仍需既有atomic-model-version-v1新鲜重验。Mock可无配置。null按后端pins_of保留为未配置，不悄悄转换成空对象；需要行编辑时用户显式改JSON。

完整JSON与逐行字段均保留本地非法原文，只有完整合法候选才emit合并整个config，顶层扩展保留。未知pin字段禁止行编辑，必须显式核对JSON，不能静默剥离。非法编辑emit validity=false，父组件须阻止跨步与保存。外部顶层其他配置变化不清非法编辑；外部pin同时变化则显示冲突，需显式放弃本地并重载。删除单条和清空JSON均为显式操作，最终仍要显式保存草稿。

## 接线

父Builder由主agent拥有：import ModelVersionConfig；新增modelPinsValid=true；在第二步以v-show保留组件、使用constraintsEpoch作为key，props modelValue=constraintsConfig、primaryAlias=form.model_alias、disabled=busy||!savingAllowed，update:modelValue=setConstraints、validity=modelPinsValid。modelPinsValid必须加入第二步校验和最终保存按钮条件，不能只隐藏按钮或只在第二步校验。

## 验证

- node --test apps/console-web/tests/model-version-config.test.mjs：6通过，覆盖完整主/辅助及顶层扩展、null/缺省/显式删除、可变标签、未知字段/非法形状/别名绑定、条数/Unicode长度、缺省版本和__proto__别名。
- Console vue-tsc --noEmit：通过。
- browser/r2-local-gaps-model.test.mjs语法通过，4条HTTP契约页待集中执行：精确保存、非法与跨步/预算修改不抹原文、未知字段保留、双宽度主辅助声明与无写。截图名model-pin-config-1440/390.png，必须实际检视后才能作为视觉证据。

## 保留缺口

未建设厂商网关目录/可信证明来源/完整漂移管理与真实模型调用；表单通过仅结构合法，不是网关验证通过。未修改已发布版本或历史Run。未单独开启服务、未运行全仓、未提交推送。只写新组件/helper及E专属测试/本报告，未改Builder、ExecutionConstraints、后端或SDK。
