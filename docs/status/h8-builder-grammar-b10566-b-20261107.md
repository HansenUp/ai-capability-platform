# 固定b10566离线grammar独审

仅下载官方固定tag小源码到/tmp/h8-grammar-b10566，不下载引擎/权重，不启动推理，不改A候选或7346正在执行的记录。官方README列出nested refs等限制，但这些一般限制不能直接证明当前schema损坏。

官方源码：
- https://raw.githubusercontent.com/ggml-org/llama.cpp/b10566/examples/json_schema_to_grammar.py
- https://raw.githubusercontent.com/ggml-org/llama.cpp/b10566/grammars/README.md

转换器SHA256：ee451dc460aa31185226e58988626f64e75ab735169fa3e484fcf16889475ae3。
README SHA256：c96b7df7ffc03181e91e88ed5a6fd095afc497c4dc9916e1896fc1d44c1af404。
实际输入取7346 frozen-input.json中的原schema，不重新生成、不读取留出标签。frozen-input SHA256：03f5659bc1d250852f6d4f8df91a85864640d5bc570b2d89b3f5835e7a064fca。

离线输出在docs/evidence/h8-mainline-20261107/grammar-b10566：frozen-schema.json、frozen-schema.gbnf、converter-warnings.log、source-sha256.json和artifact-sha256.json。转换成功且告警文件0字节。生成的operations-item仍包含SetOperation/RemoveOperation/ReplaceOperation/ProfileOperation四条分支，各op const均在自己独立规则，无共享const覆盖或rule命名覆盖。Set Any value转为通用value规则；Replace.value转为object。root oneOf三条decision分支也都保留，clarify/refuse operations为[]。

发现精确结构偏置：官方Python转换器_build_object_rule按原properties顺序输出必填字段（源码710–712），没有接受任意JSON对象键顺序。Pydantic继承令Set/Remove/Replace先path后op，但Profile先op后profile_id。因此当前GBNF一旦生成操作对象以op键起手，其余三个合法操作分支已经被语法排除，只能继续apply_model_profile。这与提示中所有op先行例子不一致，支持A发现的字段顺序根因；不需要假定模型忽略const或nested refs丢分支。

仅对证据目录schema副本做统一op/path/value/profile_id属性顺序的离线对照（diagnostic-order-only-schema.json与.gbnf），四个操作都变为op先行，转换同样无告警。此对照未替换运行中schema，也未做模型推理，不能声明修复后模型语义已通过。Python转换器不等同于已抓取的实际C++运行时grammar，故此为可复核的离线结构诊断；实际新策略仍需独立冻结后一次首轮验证。
