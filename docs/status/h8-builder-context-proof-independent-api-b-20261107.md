# 独立Runtime目录来源证明API验证

新文件 `services/runtime/tests/test_builder_context_proof_api_independent.py` 使用真实runtime.main.app及其真实Builder路由、HTTP解码与HMAC校验，TestClient发请求。仅当前Principal用依赖覆盖、planner.complete替换为计数器、审计写隔离；不启动lifespan/worker，不进行模型推理。proof签发与验证均使用真实新合同模块，不mock来源判断。

最终25/25通过（1.26秒），Ruff通过，UTF8/NUL检查干净。唯一warning为既有Starlette BlockingPortal别名弃用。日志 `docs/evidence/h8-mainline-20261107/builder-context-proof-independent-api-25-final.log`。

正例验证当前human/tenant/source session回显、context_origin=console_signed_snapshot，以及显式defaults与省略defaults、JSON key重排均按完整model_dump输入签名。仍明确context_is_authorization=false和executes_actions=false。

负例覆盖另一subject/tenant、错误key、过期/未来时间、输入变化、signature或session_id篡改、missing/malformed/oversized header、重复JSON claim、未配或错误长度/非hex服务key、仅签稀疏原body（未展开默认）、改catalog并自行重算context_digest，以及service主体/外来actor。证明错误403、服务key错误503，均断言planner.complete计数为0。caps=null不要求来源key且不得声称Console观察来源。

初次写入的新测试文件遇到非UTF8尾部，收集失败日志独立保留；重建精确源码后先23项通过，再补重复claim与key-order/default等价两项形成最终25项，不累计23为另一批新增覆盖。未修改A冻结策略、rootAPI或Cproof源码，未触发真实推理。
