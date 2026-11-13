# E：R2后续主线独立审查（2026-11-07）

## 审查范围与结论

独立检查父Agent新增草稿read-baseline CAS、B原始RunInput指纹重验、C坏质量报告失败出口，以及D两个编辑入口的版本基线。只新增独立测试与本报告，未修改生产/共享/全局文件。当前定向API/ORM验收通过；浏览器运行与整链集中验收由父Agent记录，不把本报告当作R2全量完成。

## 实际发现及修复回交

1. 并发create-only：控制两个真实Console HTTP请求均读不到同一Agent的新版本，在commit前挂起；先提交第一个，再提交第二个，初始第二个抛t_console_agent_version唯一约束IntegrityError。对应独立用例初次3通过/1失败。父已局部捕获创建分支冲突，rollback后同租户目标存在才返回409，原样复验通过。
2. 局部异常处理初稿会把已有草稿的无关IntegrityError也转为创建冲突。父已增加creating_version边界；E追加故障注入，确认既有草稿无关完整性错误原样抛出，未提交内容与审计均回滚。
3. D前端中间稿AgentLifecycle的draftKey仅含ID/version，applyIdentity未清旧revision；切换身份后手填相同目标可能使用另一主体读取的版本基线。已回交D，现key包含用户/角色/租户，成功切换身份后清空基线；Builder也按entryScope绑定。E已源码复核并新增独立页面专项。

并发用例只对已存在Agent暂替换quota upsert为只读存在性断言，避免SQLite全库写锁掩盖版本竞争；目标查询、HTTP鉴权、ORM持久化与实际唯一约束保持真实。此项证明受控交错的版本竞争，不声称MySQL并发已验。

## 验证证据

新增services/console-api/tests/test_r2_next_mainline_independent.py，共5例：冲突回滚无孤立Agent/assignment/audit；跨租户隔离与同ID合法创建；已发布快照不能由匹配revision修改；并发create-only一成功一409；更新分支无关IntegrityError不误吞。

执行：

```sh
.venv/bin/pytest -q services/console-api/tests/test_r2_next_mainline_independent.py services/console-api/tests/test_r2_draft_edit_revision.py services/console-api/tests/test_r2_console_publish_revision.py services/console-api/tests/test_r2_next_mainline_console.py
```

最终28 passed / 1既有Starlette弃用warning，1.72s。与作者定向验证范围重叠，不相加计覆盖率。新增E文件ruff通过。初次本人测试辅助函数async comprehension写法错误已修；文件追加曾出现非UTF8数据，已用完整文本重写，最终pytest/ruff通过，未涉及生产源码。

新增apps/console-web/tests/browser/r2-next-mainline-independent-identity.test.mjs：真实页面操作、HTTP替身合同，旧主体revision=7编辑后切换租户、手填同ID/version，断言提交expected_revision=0且不复制旧主体版本。node --check通过；本报告成稿时尚未运行浏览器，该验证交父集中执行。

B的source_contracts.original_source新增stored.fingerprint与message_hash(stored.messages)一致性检查，与子Run既有校验一致；C非法JSON与非字符串scope均失败关闭。E仅对其源码/作者证据和Console9例做交叉核对，未在本任务运行Runtime真实模型或整链测试。

## 保留边界

expected_revision省略仍保留旧API行为，旧客户端或缺revision的旧服务响应无法获得read-baseline保护；本批升级产品入口会对新创建提交0、对当前服务草稿提交读取revision。该兼容性不应表述为所有调用方均已强制CAS。

不扩多轮/多工具、完整Builder、真实业务/付费/生产；不提交推送。未知写结果、页面全链、资源挂载、模型质量和固定候选完整复现仍以父最终报告为准。
