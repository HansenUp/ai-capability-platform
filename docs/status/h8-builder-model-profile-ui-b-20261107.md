# B：真实目标模型选择组件

新增components/BuilderModelProfiles.vue、builder-model-profiles.ts及纯/浏览器tests；父已挂到BuilderAssistant。props为operator/sessionId/agentId/version/currentConfig(JSON字符串)/blocked/currentModelAlias?；emit apply-profile、authorization-lost、busy-change。只改变当前待编辑配置，不立即保存、执行或发布；父继续经服务端提案差异和人类确认写入。

本次human令牌只用于model-profiles GET header，读取前清空，不进会话或localStorage。投影前再次核本地当前身份，且校验session/tenant/user/target/version、available与profiles数量、元数据锁摘要、固定profile形状；身份/目标变化abort并清空旧响应。目录读取不授执行权，也不把7B planner当target。

兼容检查复用现有local_generation.validate的真实规则：tools必须空数组；rag/synthetic_rag/retrieval_config/knowledge/retrieval/draft_tools/quality_tools任何key存在（含null）即拒绝；skills/hooks/discovery/summaries/user_input/resource_mounts/model_versions按Python truthiness非空/真拒绝，不误把空数组或空对象当启用。data_class除缺省或public外拒绝，包括internal/confidential/null，不做数据降级；未知扩展完整保留；非有限数字拒绝，不在JSON克隆中变null。旧模型配置会显式替换并展示意义，不静默移除不兼容能力。

28项纯校验通过；vue-tsc通过，源码UTF8/NUL clean。3项HTTP浏览器合同通过，涵盖header令牌不持久、选择不发写请求、内部数据不可降级、错target目录不可选择。另真实签名UI1项通过：实际Runtime锁profile读取200→仅本地应用无POST→保留扩展→用户提案→用户确认→实际草稿保存alias/harness/config与模板一致，390宽无全局横溢。该live不执行目标推理，不据alias/mock名称宣称模型已运行。

证据：docs/evidence/h8-mainline-20261107/model-profile-ui-live.log、model-profile-ui-http.log、shots/h8-model-profile-saved-390.png。首次syntax检查和日志tail曾使用错误工作目录，修正为repo路径后成功；不是产品失败。真实profile服务本身的权重hash验证见h8-builder-model-profiles-b-20261107.md。

父所有共享页面已接apply只改form/config，后续统一候选和真实质量/推理链由父验收。模型全目录与规划capabilities.models本批仍不擅自扩大支持。

## 后续实际目标 LLM 链验证

同一live脚本已扩为唯一1条完整链：Bob签名用户读取真实profile→仅本地应用→提案/人类确认保存→核对已保存快照含同model_digest→显式select local_real并断言→页面登记/执行→读持久Debug事件→只读观测实际Run事件→页面ACK。使用Bob避免与C的Alice质量链争用同human账本；所有业务写均通过页面，不用API代办。

最终1/1通过（8.369秒）：model.request.local_generation绑定原锁model_digest，fresh_inference=true、offline=true；model.response.usage及Debug usage均input_tokens=28、output_tokens=2，model=Qwen/Qwen2.5-0.5B-Instruct-GGUF；真实Run为completed。登记/执行/ACK各一次。故证明目标Agent实际调用旧锁0.5B LLM，不靠local-qwen别名或Mock字样推断。未对答案正确性/语义质量作判断，不据Usage默认cost=0声称实际计费；证据billing仍unknown。

第一轮卡在测试getByLabel exact定位select（label包含option文本），未登记或执行；只读核Bob账本active为空。按实际可访问名称改combobox /^本次草稿执行模式/，并显式selectOption local_real及值断言后通过，未改产品默认或放宽模式。另按原Run真实事件协议读取model.response.payload.usage（Debug ledger才是model.usage）。初次失败保存在model-profile-target-llm-live-first.log；最终model-profile-target-llm-live.log与model-profile-target-llm-proof.json。此前仅选择保存的旧结果是同一脚本早期范围，不能与最终1条重复相加。
