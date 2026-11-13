# B2：会话正式质量来源固化适配首批

新增builder_quality.py，复用Runtime /v1/runs与/v1/quality/captures，不另建评测、审批或回执状态机。prefix /builder/sessions/{sid}/quality：GET /runs/{runid}，POST /captures/preview，POST /captures，GET /captures/by-request/{UUID}。

来源由会话target导出；签名human与当前Console主体绑定、ADMIN/owned session/归属每次重验，读取Run核run_id/agent_id/agent_version，跨目标不派质量写入。source仅投影Run最小身份/状态/last_seq元数据，不输出模型配置。正式来源资格、当前授权、原事件完整性、脱敏及证据策略由原Runtime预览/固化再验；draft attempt不能冒充formal Run，不静默发布。

preview body为run_id、fields（必含input、可加output、不可重复）、expected_last_seq(1..2000)，回显源Run与seq核对。confirm另需冻结UUID request_id、preview_digest、真正boolean consent=true；不能用1或字符串强制转换。超时/坏响应给unknown说明，只能GET原request receipt恢复，桥本身不自动重投。receipt读回agent与sourceRun及其version，再显示授权结果；重复请求实际幂等由原Runtime账本实现。

5项HTTP适配合同通过/1条既有Starlettewarning：预览→确认→原receipt恢复只派一次写、跨target Run在质量写前拒绝、三种伪consent拒绝。Runtime transport在测试内替代，仅证明桥的绑定/传参/恢复语义，不是实际Run脱敏与固化验收；真实来源与产品闭环待父集中夹具验证。最后收紧source run_id核对与最小字段投影后父可组合回归。

后续dataset按agent归属而非自身版本绑定，跨版本需原compatibility显式检查；尚未在本模块新增dataset、regression、发布动作，不把首批capture桥标B2完成。模型不拥有confirm工具，调用仅由显式人类产品动作。

## 后续获授权增量：dataset与实际regression适配

现已追加POST datasets（request_id/name/capture_request_ids），逐个读已核capture请求回执、回核来源Run与当前target version，服务端导出capture_ids；不接收任意captureID或agent/version。最多20capture请求。GET dataset与requests?action=create|freeze恢复；POST freeze绑定request_id/expected_revision，复用原账本。dataset返回明确agent_only scope，不伪造自身版本绑定；compatibility自动使用当前session version。

POST regressions只接request_id/dataset_id/expected_config_digest/consent=true，先重验当前compatibility ready且digest匹配，再由session导出agent/version调用实际Runtime回归。GET regression/by-request、read、report、POST cancel逐次核当前签名human、session、Runtime owner/tenant/agent/version绑定，跨owner或version不派动作。报告原样保留publish_eligible，不把unknown或不通过改为发布资格；没有新增发布入口。

来源资格由Runtime判定：Console签名的实际隔离draft Run可按原来源契约支持；仅attempt/echo不等于有资格Run，不能把“尚未发布”概括为不支持。

最终专项9项（早期5项为其子集），额外覆盖capture→dataset引用导出、freeze→compatibility→实际回归请求目标绑定、incompatible不派回归、跨version回归不可取消、同agent跨owner dataset不可freeze。依旧是实际Console路由/授权+Runtime HTTP transport合同，不声称实际Runtime模型子Run或UI已验；父集中真实链路另证。UUID持久回执/未知只读恢复与旧Runtime规则保持，未另造状态机。
