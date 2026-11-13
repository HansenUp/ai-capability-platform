# B：会话当前授权目录工具适配

新增builder_capabilities.py，提供三个只读入口：GET /builder/sessions/{sid}/capabilities/tools?query=&limit=、/skills?limit=、/resources?kind=&limit=。父已接main router。

每次调用先绑定本次签名human与Console主体，再核当前tenant/user的owned session、当前Agent归属与目标版本。调用方不能覆盖agent/version/tenant。saved target复用原capability_catalog.capability_catalog、skill_catalog与resource_mounts.catalog，原授权、依赖解析、版本摘要、分页不完整性及读取期间变更校验保持；完整原结果包在catalog，不静态拼接平台目录或升级service身份。

未保存目标的tools/skills明确unsupported；resources只复用builder_discovery.create_context。不会为查目录提前创建Agent。返回builder-session-capabilities-v1及真实session/tenant/user/target/category、selection_is_authorization=false、complete=false，不把目录匹配当保存/运行许可。无confirm、发布或审批工具。

4项HTTP适配合同通过/1旧warning，覆盖新建不支持且不写Agent、saved target服务端导出范围、底层撤权拒绝、覆盖scope拒绝、跨用户拒绝以及新建资源专走create-context。底层目录在本测试被定向替代，只证明适配调用与失败出口；真实MCP/Skill/Runtime目录及页面联动待父组合验收，不能以这些mock合同证明真实模型资源选择。第一次4项404因尚未接main，接线后原样4项通过，未改断言。

UTF8/NUL扫描通过。未修改旧目录、ACL、DB或已冻结的conversation/debug模块。
