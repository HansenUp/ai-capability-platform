# B：可实际执行的本地目标模型profile

新增Runtime api/builder_models.py、Console builder_model_profiles.py与两端专项tests。父已接两端main。

Runtime GET /v1/builder/model-profiles只允许当前签名human、dev/auth_required和RUNTIME_LOCAL_GENERATION=1；复用generative_model.model_catalog的原锁资产核验，再以local_generation.validate验证实际目标配置合同。只公开model_id/revision/manifest_digest与一个受支持template，不泄露权重路径、engine路径、files或凭据。缺权重available=false且profiles=[]，不降级假成功。

Console GET /builder/sessions/{sid}/model-profiles再次绑定当前human与Console主体、ADMIN及owned session目标，新Agent未保存也可读；禁止query范围覆盖。Runtime身份、digest、profile字段严格核对后最小投影。模型全目录仍非完整支持，不列未验证default-chat，也不把新7B规划权重当目标执行已支持。

实际template为profile_id=local-standalone-generation-v1，model_alias=local-qwen，harness=mock，config={data_class:public,tools:[],local_generation:{policy:locked-local-chat-v1,model_digest:<已核原锁摘要>}}。mock是既有平台生命周期，模型推理采用真实本地锁权重，不能称Echo。tools/RAG/skills/hooks/discovery/summaries/user_input/resource_mounts/model_versions不兼容；配置合并或移除必须作为可读提案差异明确确认，不静默覆盖用户字段。

Runtime5项、Console4项合同测试分别通过，各1条旧Starlettewarning。包含未验证资产不提供模板、非human/service和禁用profile拒绝、不泄露资产路径、新建只读不写Agent、错digest/工具混合/错身份拒绝。测试资产/transport替代只证明边界，真实hash另验。

实际执行verified_profiles()（RUNTIME_ENV=dev，RUNTIME_LOCAL_GENERATION=1）已通过原锁资产hash核验与local_generation.validate：available=true、1个profile；模型Qwen/Qwen2.5-0.5B-Instruct-GGUF，revision 9217f5db79a29953eb74d5343926648285ec7e67，manifest_digest d0f64600d6a33821a6382aef4dde642c1dc99492331749f17694601fccaeac00。只做资产与配置验证，未再次推理或下载；目标推理闭环沿旧R2证据，不能把hash验证新增称模型质量通过。父将补真实签名HTTP读取。

响应Console协议builder-session-model-profiles-v1，含session/tenant/user/agent/version、available、metadata、profiles、complete=false与selection_is_execution_permission=false。这是可选择的本机目标模板，不是执行许可、供应商接入或完整R5。
