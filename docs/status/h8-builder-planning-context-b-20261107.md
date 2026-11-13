# B：真实授权规划上下文

新增builder_planning_context.py与专项tests。GET /builder/sessions/{sid}/planning-context?query=，可复用build_context(sid,query,request,op)。目标与主体从owned session和签名human导出；并行复用三个原授权目录工具，每类最多5项、query最多1000、模型上下文最多16KiB。

模型projection仅tools id/name、skills name/version/manifest_sha256、resources kind/resource_id/version/sha256；没有可靠模型目录则models unsupported。每类区分verified_matches/no_verified_matches/unsupported/unavailable；complete=false及selection_is_authorization=false始终保留。context_digest绑定完整projection（排除自身），响应另绑定session/tenant/user/target/baseline revision与摘要。前后重核baseline，目录内容不作为系统指令或执行授权，实际保存/预检/运行仍由旧服务重验。

401/403/404/409等身份/撤权/目标变更直接失败，不转空匹配。502/503等来源失败明确unavailable，无可用pin；不会宣称取得完整目录。新建资源只读发现、不写草稿；MCP工具的原搜索结果未提供可靠version，故不伪造工具版本pin。保留原目录完整授权验证，不直接列平台全部能力。

测试首轮5项404因父main尚未接新router，未修改断言。待父接线后原样回归。专项测试只替代底层目录返回检验边界/投影和撤权分类，不是模型实际选择资源或生产目录验收。

源码/测试UTF8/NUL clean；未改旧目录、conversation、A planner或C页面。父负责main与真实自然语言组合接线。

父接线后原样5项通过、1条既有Starlette弃用warning。未改变初次断言或授权规则。

## 已授权后续：真实模型profile进入规划上下文

复用builder_model_profiles.profiles签名human/ownedtarget校验，第四路并行读取真实可用本地模板。models维持category四态，items最多1，严格白名单profile_id/local-qwen/mock/public/tools[]/local_generation固定policy，附model_id/revision/manifest_digest且必须与config.model_digest相等。资产不可用为unavailable，不伪造default-chat或7B target；当前模型源401/403原样拒绝，不变空授权成功。context_digest涵盖此projection，总预算仍16KiB。

前后scope同时核target agent/version和baseline摘要；只作为可选观察，不授执行权限，不允许默删冲突能力、降data_class或丢未知扩展。A另负责Runtime typedmodels和生成后delta guard，两端加载匹配前不得宣称NLP实际模型选择已完成。

最终11项专项通过/1warning（旧5包含在内），新项验证真实模板scope/digest投影、错误digest/owner/tools混搭/多个profile拒绝与模型来源撤权。测试模型目录替代只证明合同，真实模型选择仍待父/A统一验收。源码UTF8/NUL clean。
