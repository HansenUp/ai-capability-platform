# F3-SKL-03 独立终局判定（B3 lane）2026-11-13

状态：**已判定**。机器可读版：`capability-factory-f3-skl03-final-verdict-20261113.json`（不一致以JSON为准）。判据：`docs/status/capability-factory-f3-criteria-b3-20261113.json` 的 F3-SKL-03 组（5判据+6反例+组级档位规则），**判据原文未改写**。本lane只读证据与源码：逐份打开 `api/*.json` 读 status/body、读 `live.json` 断言并与文件内容逐条对照，源码侧核对 `skills.py`/`skill_sandbox.py`/`skill_sign.py`/`skills/verify.py`/`store.py`/`runner.py`/`admin.py`。未做任何运行，未改证据/`live.json`/产品代码，未提交推送。

## 一行结论

**F3-SKL-03 组档 = PARTIAL**（5条中 4×PASS_API_LEVEL + 1×PARTIAL，FAIL 0；6/6 反例覆盖）。**未达 PASS_API_LEVEL**，唯一阻断是判据第2条的“Builder第3步Skill可选集出现并勾选保存”leg 缺失（改由 Runtime admin API 直建 config.skills），叠加第1条评测回执实质为合成。C批 blocker②“Skill链级联止步scanned”在 API/运行级已实质解开（录入→沙箱→评测门→异人审批→listed→lock→运行差异→吊销失败关闭全线走通），页面与真实评测未解。

## 逐条判定

| # | 判据 | 档位 | 独立核实要点 | 缺口 |
|---|---|---|---|---|
| 1 | 同对象全链（上传→沙箱→评测→异人审批→listed） | **PASS_API_LEVEL**（评测实质降档标注） | 01 multipart 201 scanned；02 409 version_exists；03 scan.passed/rules_version=2026.10-1/4文件sha256/10用例/alice提交；04/05 沙箱；11 evaluated；13 自批403；14 bob 200 listed+manifest_sha256=8c22259b…；31 权威行一致 | 评测回执为脚本硬编码全 pass（零执行）→“评测回放”未发生；manifest.sig/kid 无任何读回 |
| 2 | 挂载与运行生效（Builder可选集→勾选保存→lock→行为差异） | **PARTIAL** | 17 lock=8c22259b…；20 发布冻结；32 t_agent_version 读回；22/23 运行期差异（skills分区51 vs 0 tokens；tools面含 load_skill/read_skill_file/run_skill_script vs 仅2个；load_skill 返回验签正文且 SKILL.md sha256=1cd0ad03… ==清单条目 vs unknown tool；request_sha256 不同） | **Builder第3步可选集出现 + 勾选保存未证**：18/19 为 Runtime admin POST 直写 config.skills，未调用 console-api `skill-catalog`/`capabilities/skills`，无页面 |
| 3 | revoke阴性（410/吊销列表/SKILL_REVOKED/新Run不静默生效） | **PASS_API_LEVEL** | 25 revoked；26 410 skill_revoked；27 列表含同 sha；28 新Run仅3事件：run.error SKILL_REVOKED + state failed，无 tool.result/正文；29 revoke前Run事件逐字保留；30 沙箱409 | “即时”由脚本 `SKILL_REVOCATION_TTL_S=0` 强制（默认30s），未披露 |
| 4 | 越权阴性（声明能力⊄授权→409） | **PASS_API_LEVEL** | 16 tools/discovery_scope 均空 → 409 capability_not_granted，指名 cap.ticket.search；源码同判定 | 单点注入，无部分授权边界 |
| 5 | 全链同源可对账 | **PASS_API_LEVEL** | 34 八处 manifest_sha256 全等 8c22259b…；31/32 实读 cg_skill_event 6事件全序、cg_skill_sandbox=2 且未混入 skill_event | 31/32/34 为脚本派生摘要而非原始行 dump |

## 关键证据抽查（实际读到的字段）

- **录入真实**：`01` POST /skills `multipart{field:package, filename:skl03-fullchain.tgz, bytes:856}` → 201 `{status:scanned}`；`02` 同 name@version → 409 `version_exists`；`03` 带 `scan_report{passed:true,rules_version:2026.10-1,findings:[]}`、`submitted_by:alice`、`manifest_sha256:null`、SKILL.md 正文含 `SKL03-CHAIN-BODY-MARKER-7f3a`。
- **沙箱是真执行**：`04/05` stdout=`{"marker":"SKL03-SANDBOX-OUTPUT-MARKER","echo":"总结工单 T-1001","length":11}`——length 由脚本按 stdin 实长算得（11 字），两次 audit_id 不同但 stdout 逐字一致、output_digest 同 `c4c77cb0…`、duration 113.759/104.863ms；`07` 两条 append-only 审计（operator=alice, entrypoint=scripts/summarize.py）；`06` 与 `03` **逐字节相同**（状态仍 scanned）；`09` 无 scripts 包 `mode=instructional, executable=false, reason="package has no scripts/*.py"`。源码 `skill_sandbox.py`：`sys.executable -I -B runner` 子进程 + 独立临时目录 + 最小 env + 10s 超时强杀 + socket 禁网 shim，只写 `cg_skill_sandbox`。
- **eval 回执来源（降档点）**：`11` 200 `evaluated{run_ref:"local-synthetic:skl03-run-0001", pass_rate:1.0}`；`10` 伪造 0.9 → 409 `eval_inconsistent "pass_rate 0.9 does not match items (1.0000)"`。网关确实核了“每个用例各一次 + rate 重算 + 阈值”，但 `items[].passed` 全由脚本写死（`[{'id':f'c{i:02d}','passed':True}]`），**链上没有任何一次用例执行/模型回放**。故只能记“回执一致性门通过”，不得记为评测回放。
- **双人审批**：`13` alice 自批 403 `self_approval_forbidden`（源码 self 检查先于 PDP）；`14` bob 200 `listed{reviewed_by:bob, signed_at:…, manifest_sha256:8c22259b…}`；`15` listed 再批 409；`12` 对第二对象 skl03-doc（scanned）审批 409（门真实，但主对象未做“先审批后评测”注入）。
- **挂载/运行差异是真差异**：`22` `context.assembled{skills_lock:[8c22259b…], partitions.skills=51, tools:[ticket.search,read_artifact,load_skill,read_skill_file,run_skill_script], skills:["skl03-fullchain"]}`，`tool.result.skill{manifest_sha256:8c22259b…, path:"SKILL.md", sha256:"1cd0ad03…"}` 与 03/14 清单条目**同源**；`23` 对照 `skills=[] / partitions.skills=0 / tools:[ticket.search,read_artifact] / load_skill→{"error":"unknown tool"} / request_sha256=045f31d8…≠da42720d…`。差异来自运行期工具面/分区/验签正文，不是 config 字段本身。
- **吊销失败关闭**：`28` Run 事件仅 `run.created → run.error{code:SKILL_REVOKED} → state submitted→failed(reason="skill verify")`，无 context.assembled、无 tool.result、content 空；`29` 与 `22` 逐字节相同。源码 `runner.py:694-703` + `store.check_not_revoked` 证实为真实实现。
- **同源对账**：`34` 八处 sha 全等；`31` `cg_skill_version{status:revoked, sha, alice/bob, eval_items:10, rate:1.0}` + `cg_skill_event=[submitted,scanned,evaluated,approved,listed,revoked]` + `sandbox_audits_rows:2`。

## 组档与反例

- 组档规则：“PASS_API_LEVEL = 真实HTTP完成全链同等证据（异人身份真实），无页面则最高此档”。第2条 leg 缺失 → 全链非“同等” → **组档 PARTIAL**。
- 6 条组级反例覆盖：自批（live 403）／旁路直入 listed（live 409 + `_move` 机制；阴性用第二对象）／夹具冒称（本链真实上传，00a/00b 仅为环境夹具）／revoked 仍生效（live 失败关闭）／配置冒称生效（live 运行事件差异）／环节换对象（live 八处同 sha）。**6/6 覆盖，无 FAIL 触发**。
- 未覆盖：U-1 Builder 可选集/勾选、U-2 真实评测回放、U-3 页面档、U-4 默认30s TTL窗口、U-5 沙箱禁网负向探针（属 F3-SKL-01）、U-6 跨租户不可见（属 C-CAP-02）、U-7 全行 dump。

## 发现的问题（6条：实质2／表述过度3／证据形态1）

1. **I-1（实质）** `live.json` 步骤3 档位仍标 `PASS_API_LEVEL`，仅以 limit 文字披露“回执来源=本地合成”；实际是零执行的硬编码全 pass，“合成链路”措辞弱化了“没有评测发生”。
2. **I-2（实质）** 环境开关未披露：脚本注入 `SKILL_REVOCATION_TTL_S=0`（每检必拉吊销列表）与 `GATEWAY_ENV=dev`（关闭 `run_ref` 必须 `langfuse:` 的生产强校验）。二者正是“吊销即时”“合成 run_ref 可接受”的成立条件，`live.json environment` 未列。
3. **I-3（过度表述）** “平台 ES256 签名（kid/mfa）”：无任何证据文件读回 `manifest.sig`/`kid`；`mfa` 在判据、契约、源码中均无对应物（`skill_sign.sign` 只产出 `{alg,kid,sig}`，kid=RFC7638 指纹）。签名存在仅由 Runtime 验签成功间接证明。
4. **I-4（过度表述·轻）** “每次运行均留 append-only 审计”：07 只读回 2 条，第三次（instructional 包）审计行未读回。
5. **I-5（过度表述·轻）** 步骤8 “评审后沙箱 409”：30 的实际拒因是 `revoked`（“sandbox runs are for pre-review versions”）。
6. **I-6（证据形态）** `runtime.log` 为 0 字节、`gateway.log` 仅 1 行启动告警，日志类证据为空；`24/31/32/34` 为脚本派生 note（与原始文件一致，但非原始 dump）。

## 升级路径（要 PASS_API_LEVEL）

1. 在 revoke **之前**调用 `GET /agents/{id}/versions/{v}/skill-catalog` 读回该 listed 对象 + 保存回读 `config.skills`（该端点存在：`capability_catalog.py:294-345`，源即网关 `status=listed`）；
2. 用真实回放替换合成回执（skill_eval/模型按 cases 执行，产出 must_call/contains），或把第1条与 C-CAP-02 评测口径显式降为“回执门已验、回放未做”；
3. PASS_PRODUCT 另需浏览器全链取证。

## 边界

仅本地合成；真实HTTP仅回环；F3-SKL-01/02 反例不属本条（沙箱步只按 SKL-03 判据引用口径）；C-CAP-02/05/08 档位变动见 `capability-catalog-c-cap02-05-08-addendum-20261113.json`；不提交推送。
