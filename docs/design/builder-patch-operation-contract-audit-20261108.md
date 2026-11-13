# Builder v3 操作契约只读审查

本说明根据当前Runtime实现逐项核对，不读取B剩余盲验标签，不调用LLM，不修改冻结模型代码。
当前完整Draft响应仍为`builder-plan-v1`。下表描述的是待确认草稿变换，均不执行或保存Agent。

## 每种操作的实际输入、读集和写集

| 操作 | 输入 | 读取 | 写入与保留 | 拒绝前置 |
| --- | --- | --- | --- | --- |
| set | path字符串数组、任意有限JSON value | 路径中间对象；若value为对象，读取目标旧对象以保留未指定兄弟 | 顶层system_prompt/model_alias/harness只可单字段set；config需子路径。对象递归merge；标量/数组/null整值赋给目标键。允许新键及缺失的中间对象 | 未知根、config根、数组或标量中间节点、禁用键、深度/字节超限、与其他写集重叠 |
| remove | config子路径 | 所有中间对象与目标键存在性 | 删除目标键；其他字段不变。删除null与保留键设null不同 | 目标缺失、非config子字段、数组穿透、污染键、重叠 |
| replace（v3） | config子路径、任意有限JSON value | 所有中间对象、目标键存在性 | 完整替换一个已有字段，可跨JSON类型；不merge、不删除键、不创建缺失键；数组整体处理 | 缺失目标或父对象、非config子字段、数组穿透、污染键、非有限数、重叠 |
| apply_model_profile | 当前观察中的profile_id | 当前verified_matches模型目录、旧生成模型元数据锁、基线data_class/tools/辅助路径/执行模式 | 原子写model_alias、harness、config.data_class、config.tools、config.local_generation。人设和所有其他扩展不变；摘要由平台从目录解析，模型不抄写 | 未观察/不可用ID、超过一次profile操作、基线非public或有不兼容能力、任何展开写集冲突、最终配置不兼容 |

v1/v2的replace继续只允许已有对象被对象替换；v3有独立操作类型/Plan/schema与apply分支。
历史schema及提示hash保持，不能用v3解释旧的`replace scalar -> {}`失败为正确null。

## 全局边界

最多16个操作。路径最多10段、每段1–128字符；禁`__proto__`/`constructor`/`prototype`新路径和递归新值。
新值与最终Draft有JSON深度/字节预算，有限数严格区分null/false/0等值。
已有opaque扩展即使有同名禁用键也原样保留，不作为新写目标。

写集检查采取保守前缀冲突：相同路径或父子路径都拒绝，**即使重复的是相同值或无操作效果**。
对象set的写集按所选整个path计，不按实际叶子放宽。profile按上述五个展开路径检查，而不是只看profile_id。
所有效果只在deepcopy上处理，任一后续验证失败不改变原baseline，也不返回可确认的部分草稿。

最终Draft再次验证：新增工具用观察到的name（非id）；Skill用name/version，显式hash必须匹配；资源用完整固定pin。
已存在的基线引用可保留，但不据此推断当前执行许可。
synthetic_rag/local_generation/draft_tools/draft_lifecycle/quality_governed/model_versions等绑定不能凭空增加、修改或删除；
新增local_generation只可由已观察profile操作解析，最终仍需standalone兼容验证。
当前human/tenant、目录来源和实际save/preflight/Run授权在工具数据之外重验。

## 当前提示的可知性核对

| 实现要求 | v3提示现状 | 说明 |
| --- | --- | --- |
| set递归merge、replace整体替换、null不删除 | 已明确 | v3任意有限JSON替换及目标已存在已写明 |
| 根白名单、数组不索引、重复/父子路径冲突 | 已写一般规则 | 未明确“值相同也冲突” |
| set可创建中间对象，不能穿过现有标量 | 不完整 | 示例暗示新键能力，未完整描述父对象条件 |
| remove必须已有键 | 已写 | config子字段限制由一般路径规则约束 |
| 禁污染键/数值有限/整体字节预算 | 部分写明 | v3已说明有限JSON，污染键及具体预算未完整列出 |
| profile只接受当前目录，不手写local_generation/哈希 | 已写 | 不应将观察当执行权限 |
| profile实际原子展开五字段 | **缺失** | 模型看不到工具真实副作用的完整声明 |
| profile展开后与普通set/remove/replace冲突 | **缺失** | 一般“路径不冲突”不能告知隐藏展开路径 |
| profile最多一次；调用后不必再写新建默认模型字段 | **缺失** | 容易重复写tools=[]、alias或harness而被拒绝 |
| profile前public/无工具Skill资源RAG等，冲突须澄清 | 已写 | 不允许静默清理、internal降public |

早期v1曾明确profile展开字段冲突，v2重写时丢失，v3仅修replace类型而继承了这个缺口。
这是确定的工具说明缺漏；不能据此反推已丢失raw的产品失败一定属于该原因。
B首个profile native case的overlap事实及是否冗余/真正矛盾，由其原始证据单独判定。

## 后续版本的约束

下一提示版本应完整声明profile输入、五字段原子写集、最多一次、不能重复默认字段；
允许与人设和不重叠普通扩展同批。已有配置与模板冲突时澄清，不删除冲突内容。
所有操作应列出现有/新建键条件及统一的相同/父子写集禁则。

修复应发生在生成前的版本化工具说明和独立预冻结反例中，不能放宽冲突保护、
事后丢掉模型写入、重标旧失败或替模型补操作。旧v3证据保持不变。
