# C-CAP-02（高档）/05/08 重判addendum（F3批B3独立判据lane）2026-11-13

状态：**已判定（2维持 + 1有界升级）**。机器可读版：`capability-catalog-c-cap02-05-08-addendum-20261113.json`（不一致以JSON为准）。授权依据：`capability-factory-f3-three-agent-plan-20261113.md` §1.4（Skill 真实全链解锁 C-CAP-02高档/05/08）。本lane只读证据文件与源码逐份独立核实，**未做任何运行**；不改冻结判据（`capability-catalog-criteria-b3-20261112.json`）、不改旧verdict（`b3-final-verdict.json`）、不改 `live.json` 与证据目录，仅追加本判定记录。F3-SKL-03 逐条判定见 `capability-factory-f3-skl03-final-verdict-20261113.json`。

## 一行结论

**C-CAP-02：维持 PARTIAL**（高档 PASS_PRODUCT 明确不得判；PASS_API_LEVEL 亦不予给）；**C-CAP-05：维持 PARTIAL**（Skill 可选集/勾选保存/三类共存均未证）；**C-CAP-08：PARTIAL → PASS_API_LEVEL（有界升级）**。C批 blocker②“Skill 链级联止步 scanned”在 API+运行级实质解除，剩余面为页面选择与真实评测。

## 证据对象

`skl03-fullchain@1.0.0`，`manifest_sha256=8c22259ba8eba0fbc5c95b273ffca94cc3099e2befbae1f278b1b6247f238c2a`，提交人 alice / 审批人 bob（异人）。证据根：`docs/evidence/weekly-builder-delivery-20261113/capability-factory-f3/skill-fullchain/parent-e2e/`（api 39份 + live.json）。

### C-CAP-02（产品页上传→扫描→评测复核→异人approve→listed）

| 判据 | 旧状态 | 本批新证 | 判定 |
|---|---|---|---|
| 1 上传真实/扫描/失败出口 | 已PASS | 01 multipart 201 scanned、02 409 version_exists、03 scan_report passed+rules_version+逐文件sha256、submitted_by=alice | PASS_API_LEVEL |
| 2 评测提交走既有链 | **未跑** | 10 409 `eval_inconsistent`（覆盖/重算口径真实）、11 200 `evaluated{pass_rate:1.0}` | **PARTIAL**（网关复核真实，**回放未做**） |
| 3 审核复用S9/异人/禁自批/签名/事件 | **未跑** | 13 自批 403 `self_approval_forbidden`；14 bob 200 listed（reviewed_by/signed_at/manifest_sha256）；15 再批 409；25/26 revoke+410；31 六事件全序实读 | PASS_API_LEVEL |
| 4 版本不可变+租户隔离 | 半 | 409 `version_exists` 已证；**跨租户不可见本批未注入** | 半 |
| 5 治理字段服务端产生 | 已PASS | 请求体仅 run_ref/pass_rate/items；签名/摘要服务端生成（无负向注入） | PASS |

**为何维持 PARTIAL（不升 PASS_API_LEVEL，更不升高档）**

1. **评测回执实质**：`items[].passed` 由脚本硬编码全 `true`（`scripts/verify_skill_fullchain_e2e.py:563-593`），链上零用例执行、零模型/skill_eval 回放；网关只验“每个用例各一次 + rate 重算 + 阈值”。判据2 的“**触发评测回放**”实质未满足。`live.json` 以 limit 文字披露了“回执来源=本地合成”，但步骤 verdict 仍写 PASS_API_LEVEL，属档位与实质不符（B3 已在 F3 判定 I-1 记）。
2. **跨租户隔离**（判据4后半）本批无注入。
3. **档位字面**：PASS_API_LEVEL = “经Console真实HTTP完成全状态机链（含异人审批身份）”。本链直连 capability-gateway（127.0.0.1:56065），**未经 console-api 转发**，亦无页面。
4. 辅助发现：生产网关对非 `langfuse:` 的 `run_ref` 会用 `eval_evidence_required` 拒绝（`skills.py:403`）——该强校验是正向机制，但本批 `GATEWAY_ENV=dev` 关闭了它，且该开关未在 live.json environment 披露。

**若父流程要记 PASS_API_LEVEL**，须先补：真实回放（P1）+ 跨租户注入（P3），并在记录中写明“未含 Console 转发/页面/真实模型评测”。B3 本lane不代父放宽档位。

### C-CAP-05（Builder 第3步从目录选取工具/Skill/知识库，保存回读一致，准入覆盖）

维持 **PARTIAL**。新证只多给了一条“listed skill 可被运行期消费”（17/20/22），但本条核心维度仍缺：

- 判据2“listed skill **出现在 Skill 可选集并可勾选**”：39 份证据无 `GET /agents/{agent_id}/versions/{version}/skill-catalog`（或 `/capabilities/skills`）调用。该端点真实存在（`capability_catalog.py:294-345`，源即网关 `status=listed`），但本链没用；挂载改由 Runtime `POST /admin/agents` 直写 `config.skills`（18/19）。**且对象 listed 后约 1 秒即 revoke，事后无法用同对象补查可选集**。
- 判据2“三类自建能力（工具+Skill+知识库）同一版本共存”：知识库 leg 本批未跑。
- 判据1/3/4 的 Console 保存链（revision 前进、四字段等值、显式确认卡）本批未走。
- 页面操作仍无 → PASS_PRODUCT 不成立。

工具维度既有 PASS 质量依据保持不动；不得因 F3-SKL-03 走通而升级 C-CAP-05。

### C-CAP-08（挂自建Skill的Agent运行生效）

**PARTIAL → PASS_API_LEVEL（有界升级）**。四项判据逐项成立：

| 判据 | 证据 | 判定 |
|---|---|---|
| 1 lock 冻结 + 内容生效 + 可观测行为差异 | 17 resolve lock `8c22259b…`；20 发布冻结；32 `t_agent_version.skills_lock` 读回；22 `context.assembled{skills_lock, partitions.skills=51, tools 含 load_skill/read_skill_file/run_skill_script}`，`tool.result.skill{manifest_sha256=8c22259b…, path=SKILL.md, sha256=1cd0ad03…}` 与清单条目同源；23 对照 `partitions.skills=0`、`load_skill→unknown tool`、`request_sha256` 不同 | PASS_API_LEVEL（非 config 冒称） |
| 2 绑定 name@version+manifest_sha256、发布链生效 | 发布链（非调试链）；Run 事件与 tool.result 均带同 sha | PASS_API_LEVEL |
| 3 吊销即时性 | 25 revoked、26 410、27 列表含同 sha、28 新 Run `run.error SKILL_REVOKED`+`state failed`+无 tool.result、29 revoke 前 Run 可读 | PASS_API_LEVEL（有条件） |
| 4 越权声明 409 | 16 `capability_not_granted` | PASS_API_LEVEL |

**必须同时声明的限制（L1-L4）**

- **L1 差异类型**：`HARNESS=mock`（cost=0，model='mock'）下，差异是“技能工具面 + 验签正文可用性 + 分区预算”，**不是**“模型按 SKILL.md 改变输出结构”（回答是 mock 回显 `工具结果已收到：{…}`，未出现 问题/处理 结构）。**不得转述为“指令跟随生效/生成式生效”**。若父流程要求模型侧指令跟随，本条应退回 PARTIAL。
- **L2 即时性条件**：脚本注入 `SKILL_REVOCATION_TTL_S=0`（每检必拉），`live.json environment` **未披露**；默认 30s TTL 窗口内已挂 Agent 行为未测。不得表述为“任意配置下即时吊销”。
- **L3 挂载来源**：Agent 由 Runtime admin 直建、`config.skills` 预置，**非 Builder 第3步保存**；C-CAP-05 选择 leg 仍未闭。
- **L4 无页面**：PASS_PRODUCT 不成立。

## 跨条不自洽检查

F3-SKL-03 判据2（PARTIAL）与 C-CAP-08（PASS_API_LEVEL）**不矛盾**：前者要求“Builder 可选集出现并勾选保存”（产品路径），后者要求“挂载后运行生效”（运行期语义）。C-CAP-05 不升级而 C-CAP-08 升级同理：“能选择”未证，“挂上后生效”已证。

## 未闭口径（punch）

P1 真实评测回放（C-CAP-02 判据2 唯一实质缺口）／P2 console-api skill-catalog 可选集读回 + Console 保存回读（revoke 前；C-CAP-05 与 F3-SKL-03 判据2 共同缺口）／P3 跨租户不可见注入（C-CAP-02 判据4）／P4 默认 30s TTL 窗口与 gateway 不可达时 fail-closed／P5 `manifest.sig`/`kid` 读回与治理字段负向注入／P6 浏览器页面全链取证（PASS_PRODUCT 唯一路径）。

## 边界

仅本地合成；真实HTTP仅回环；C-CAP-02/05 冻结文本、其余 C-CAP 行判定、旧 verdict 文件均不改；本 addendum 不改变 F3-SKL-03 组档；不提交推送。
