# 自然语言选择真实本地模型整链：冻结场景

状态：脚本已完成静态语法检查，尚未运行推理；等待父任务确认两端模型上下文与新版规划策略及夹具一致。

脚本：`apps/console-web/tests/browser/h8-builder-natural-model-live.test.mjs`。默认跳过，只有显式 `H8_NATURAL_MODEL_LIVE=1` 才运行；不可重试模型失败、人工 picker 补配置或通过 API 代办业务写入。

场景使用 Bob 和公开社区阅读书目需求，首次自然语言明确人设、已验证本地生成模型选择及 `x_reading` 扩展。首次提案必须来自冻结目录的唯一真实 profile，未确认前 Agent 不存在。页面人工保存后，再用自然语言只改人设，要求模型/harness/完整 config（含扩展）与实际已保存基线完全相同；再次人工确认保存 revision 2。

随后同会话页面显式选择 local_real，登记、一次执行、读事件并 ACK。断言实际 Run 完成、snapshot digest 一致、model.request 的真实 local_generation digest 与观察目录一致、fresh_inference/offline 为真、model.response 中真实输入输出 token 为正且模型 ID 匹配。答案内容不用于替代执行证据，不声明质量评测通过。

业务写入均来自页面，脚本只读 Agent 和 Run 事件用于独立核对。断言没有手动建会话/手动提案/模型 picker 请求；两次规划、两次人工保存和真实调试始终同 session。失败时保存首个原始响应、阶段、页面截图和告警，不自动换 UUID 重投或降低断言。

静态验证：`node --check` 通过。实际 UI 与模型结果待执行，不计入已通过项。

一次真实探索已执行并失败（45.670秒），不是准入通过。加载父匹配signed-context/typed-v2夹具，源SHA与采样schema摘要先冻结在natural-model-deployment-freeze.json。首提案completed/propose，context_origin=console_signed_snapshot、context_session_id同当前sid、schema_sha256=56d0e9198e16f90ead7eaae47c202676a025842b2a90e2deb46b4b320c11c90c、rawsha/operations/fresh native无repair证据均通过。

首个模型输出仅set人设、tools=[]、x_reading扩展及model_alias=local-qwen，没有apply_model_profile，导致最终harness=null且config缺data_class/local_generation；真实目录profile要求harness=mock并有锁定local_generation。因此在harness比较处严格失败，未改冻结需求或预期、未用人工picker补配置、未自动重试。人设与扩展本次正确不能代替模型选择合同通过。

只有一次startup POST，manual session/proposal/picker为0，conversation后续轮为0；人工保存0、Debug prepare/execute/ACK均0。第二轮保留扩展及实际目标LLM执行未到达，不能声明通过。原始完整status/body、原model_operations和观察目录、截图保存在natural-model-first-failure-1794065553178.json/.png，日志natural-model-live-first.log。首轮原始操作摘要SHA d21cc5207ef3450fafe2118d8909a930fd41f86095e8d7efb449534e5148a558，实际planner输入1288/输出90 tokens。已立即通知父释放A源码锁，既有typed-v2准入NO_GO维持。
