# 四步表单可运行模板与精确配置

四步人设/模型步骤复用BuilderModelProfiles，使用当前ADMIN签名human的GET /builder/create-context/model-profiles。该入口不要求伪Agent/session、不创建业务对象；session版原目录保持。create/session协议与scope分别严格解析，摘要仍必须匹配受核模板；token发送立即清空。显式“用于本次编辑”仅更新别名/harness/完整合并配置，保留未知扩展；当前工具/资源/其他模式冲突或非public不默删降级。作用域变化或迟到身份变化清缓存和表单敏感内容。

选择器读取控件不再使用嵌套form，避免模型读取顺带提交四步外层表单；令牌输入Enter只触发目录读取。模型下拉包含本次选择别名，并显式aria-label便于键盘和精确辅助定位。

高级配置中“保存展示与发布范围信息”新建默认勾选，标准新建基础必填与默认metadata/scope行为不变。取消勾选时完整JSON的presentation/release_scope原样保留，不自动注入或删除。已有配置保存仅同步用户明确改过的展示/范围字段，未选字段和缺省组不补齐；不会为了NLP等价改写NLP原Agent。精准模式并不绕开能力、模型、资源或执行约束验证。

builder-metadata helper5、create-profile helper3与旧model helper28共36pass；组件HTTP新四步5+原session3共8/8pass（c-form-model-http-final.log），覆盖local模板不保存/不误推进步骤、实际四步精确savePOST保留x_reading且无metadata注入、标准默认、编辑缺省不补、工具冲突、迟到身份清空和旧session目录边界。types/diffcheck通过。首轮7/8仅模型别名label含option导致精确采集失败，已补明确aria-label并保留首轮日志，没有改预期字段。

本段为HTTP替身和类型/纯helper证据，不证明真实model资产或模型执行。A负责匹配新API夹具下的独立四步vs自然语言完整四字段等价和各自Run/质量/灰度；不复用旧NLP质量资格。

最终scope补强：AgentBuilder在storage/focus、go/save及load返回前检查当前工作身份/目标，旧异步读取和保存回执不能投影到新身份；清空配置、预算、挂载和恢复链接，保留重新读取出口。step4无picker时同标签身份变化保存前也阻断0 POST。c-form-model-http-scope-final.log最终新四步6+原session3共9/9通过（8.65秒），与此前8项集合重叠不累加；最后types/UTF8/NUL/diffcheck通过。真实等价整链仍归A独立执行，不把此HTTP替身通过写成实际模型执行。
