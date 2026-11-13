# R2交互与合成写安全质量重放（2026-11-06）

用户明确授权八角色三槽继续主线。上一批已验执行治理，本批补source→固化冻结→新子Run实际重放→新审批→质量报告→发布的缺口。仅本地合成，不扩算法/真实业务/付费/生产，不提交推送。

实际阻断：capture/regression主动拒draft_lifecycle/draft_tools；证据白名单拒input/approval/tool；execute遇挂起直接STOPPED_PARTIAL；没有质量子Run的原snapshot授权/受控续跑及页面入口。已有审批、input、broker operation、Run租约与质量绑定须复用，不能复制审批或人工伪造事件/终态。

|角色|唯一作者范围与出口|依赖|
|---|---|---|
|A|只读缺口核对/安全契约报告|首批|
|B|新quality/interactive_evidence及测试，冻结合法输入与真实事件|首批|
|C|新quality/write_evidence及测试，原审批/调用证据与新审批约束|首批|
|D|api/quality_regressions及新execution/quality_replay，实际新子Run暂停/续跑/单次派发|A/B/C|
|E|quality共享服务及capture/context，冻结/重验/回归报告/显式scope|B/C/D|
|F|质量工作台/草稿入口与新审批待办/继续执行产品交互及测试|契约稳定|
|G|独立撤权/篡改/审批复用/并发幂等/未知结果安全审查，只新增tests/report|集成|
|H|新真实UI交互与写质量发布闭环及独立验收，只新增browser/report|前后端集成|

首批A/B/C，A完成补D，B/C完成补E/F，最后G/H，最多3活动子agent，无嵌套。父独占messages/user_input/draft绑定、runner/broker必要接线、Console发布门禁、SDK/迁移/夹具、全局清单与最终候选。

交互只一个真实request_user_input，冻结公开合成answer/schema/原事件，回归重新请求再通过真实input输入，不伪造tool.result。写仅ticket.close_batch/T-SYNTHETIC-*，每个新子Run须另一当前人员重新审批新参数指纹与期限，批准后由发起人显式继续；未批/拒绝/撤权/未知/重复派发都不得产生有效发布报告。原审批只作来源证据，不授新执行资格。实际每Run独立operation幂等，未知不自动重试。

验收为产品页面完成两条新主线，失败/撤权/拒绝/未知单列，旧15真实UI及原质量scope兼容；固定源码完整核心/迁移/构建复现后统一验收。Console39和181编号保持，局部交付不代表完整R2。
