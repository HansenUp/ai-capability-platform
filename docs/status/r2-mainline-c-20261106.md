# C：安全0%候选桥与质量报告返回发布

2026-11-06。仅改AgentLifecycle.vue、新release-handoff.ts及C tests；未改服务端门槛、质量评分或写账本。

## 真实基线与修复

root已在formal隔离真实UI创建新Agent，缺引用只读重算失败后，将灰度设0%并填写评测主体，仍因旧evidenceBlocked无条件禁用发布按钮。prepare和服务端原本仅正比例要求质量证据；本批把按钮禁用条件也统一到requiresReleaseEvidence。0%+非空白名单仍由prepare和服务端验证，正比例失败/未知证据仍阻断。

新增“清空旧引用并准备0%候选”仅修改当前表单，明确填写真实评测主体后再显式确认预发布；不会自动写入，不把候选预发布说成质量通过。给已发布候选到正式调试、同Agent/版本评测中心的资源导航，UNKNOWN/确认中隐藏导航并禁用准备按钮。

返回发布的quality_ref只接受规范quality UUID且query Agent/版本与已读取选择精确匹配，自动预填仅为未核验提示；不自动GET evaluation或执行写。身份应用使该hint消耗，重新选择其他版本不挪用原hint；每次选择仍清旧结果，发布前继续现有只读和服务端重验。未把query当授权或资格，不携令牌/正文。

## 检查

- node --test release-handoff.test.mjs + r2-quality-console.test.mjs：5通过。
- Console vue-tsc：通过。
- 新r2-mainline-release.test.mjs：4浏览器用例语法通过，待主agent集中执行；覆盖旧失败不阻0%、返回hint不自动核验/写、无效ref/资源导航、UNKNOWN锁不解除。
- 未开服务、未跑全仓或自行浏览器；真实UI整链出口由B/root集中验收，C交付本身不宣称完整主线已通过。

保留：仅本地model-free/public/纯文本质量策略；实际归属、候选快照、评分来源与正比例放量门槛仍由服务端裁决。主线仍需D/E/F/G完成上下游接线。
