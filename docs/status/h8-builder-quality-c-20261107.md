# 8小时主线 C3：同会话显式质量固化

2026-11-07。组件与真实新链已验证：父重启含0013/0014的夹具后，c-quality-first.log为12/12通过（HTTP11+真实调试/固化/两次书签恢复1），本增量未借旧调试9项背书。

BuilderQualityCapture.vue嵌入C所有BuilderSessionDebug的已ACK、COMMITTED、实际Run completed且支持质量来源区域。当前Run ID来自原严格draftQualityHref资格判断，不把attempt或Mock-only当正式质量来源。组件使用当前session-target质量适配器读取实际Run，再在相同短暂token下读取quality/state；只有scope匹配、verified_current_read且actual capture.source_run_id匹配当前Run时才恢复。服务端bookmark_is_receipt=false，pointer不当回执。

人类流程：核对Run/末序号 → 选择是否包含输出 → Runtime脱敏预览 → 显示将保存的输入/预期答案/政策/warnings → 明确consent → 生成固定request UUID并确认固化。preview/receipt重用原quality-chain.ts严格解析并追加当前target/Run/seq/fields/previewdigest绑定。没有模型确认或发布工具；固化不代表回归通过。

未知固化保留原UUID，锁新写，仅GET by-request恢复。为了同标签刷新锁，sessionStorage只保存scope分隔的request_id/run_id/preview_digest，不保存token、输入、输出或成功状态；读取后还须真实服务端回执。存储不可用时明确警告，当前内存锁不解除。404恢复不能当写入未发生；普通来源404/401/403清旧敏感投影。父的成功后server导航书签恢复跨标签已完成capture，跨端未知RPC没有因此被冒称解决。

全部用户token每操作发送即清，仅本次header，异步返回前重查当前tenant/user/role；当前props/session/Run改变清全部旧正文。待核对固化持续向父发busy锁，避免新调试或会话切换丢恢复上下文。服务端/模型文本均转义显示。

静态验证：当时前端单元15项通过（conversation6/debug4/quality5），后续加regression6累计21；新增h8-builder-quality-http.test.mjs三项已通过：无consent不固化/令牌不进body和存储、丢响应刷新只GET原UUID、错事件预览拒绝。已有真实debug脚本扩展为ACK后刷新server previous_attempt → 同会话真实脱敏/明确固化 → 刷新经quality/state恢复同capture、POST仅一次，再跳既有质量中心读来源；已在新夹具真实通过。

随后已新增BuilderQualityRegression，dataset/freeze/compat/实际regression/report与人工发布交接真实通过，见h8-builder-regression-c-20261107.md。原0.5B自然语言两例仍实际误拒绝，未改断言。无真实业务/付费/生产/提交推送。
