# R2候选复现工具与验收说明

更新：2026-11-06。此工具服务本次“固定候选→重复构建/冷启动/关键流程”出口，不提交、不推送、不安装依赖、不接真实业务、不部署。候选输入与最终输出分别固定；历史input验证不代替本批output最终验收。

## 固定输入

`scripts/verify_r2_candidate.py`读取tar.gz和JSON manifest，格式沿用`candidate-input.json`：`files:{relative_path:sha256}`和`archive_sha256`。manifest只当数据读取，不能提供执行命令。完整复现要求工具本身也在固定候选内，当前工具SHA须匹配manifest，防止用变化后的验证器为旧候选背书。

安全解压只写自有私有临时目录：逐文件流式读取，拒绝绝对/父目录/非规范/反斜杠路径、依赖/`.git`目录、symlink/hardlink/设备/FIFO、重复/缺少/额外文件、重复JSON键、hash差异及超过体积上限。不会调用`tar.extractall`，不会解压到现有项目；文件用EXCL/NOFOLLOW创建并丢弃权限特殊位。

## 来源证明与隔离

- Python使用候选各`services/packages/harness-adapters/mcp-servers/*/src`的PYTHONPATH优先，保留原本虚拟环境的第三方依赖。独立子进程断言`runtime/console_api/ai_contract.__file__`都在解压候选；核心测试session结束时扫描已导入模块，发现工作区第一方源码即失败；runtime/console_api/ai_contract及候选第一方包即使被旧venv安装副本遮蔽也拒绝，不仅检查三个顶层包。
- 子进程环境仅白名单基础shell变量，重建dev/Mock/临时SQLite/临时工作区和loopback不可达默认源，不继承外部数据库、Redis、Vault、真实模型key、节点注册或生产设置。关闭pytest第三方自动插件加载，显式加载asyncio及来源审计插件。
- 各用全新临时SQLite执行候选Alembic CLI冷迁移；另用独立SQLite调用候选`init_db()`，核对当前revision与候选迁移head，导入及迁移目录也必须属于候选。
- 核心测试固定为模型版本及P1边界/scope、Runtime/Console发布revision CAS、上下文来源、资源挂载/执行、上下文计量及Console资源/实际入口集成11个文件。不会自动扩大为全仓测试，不运行真实付费模型live联调或Docker演练。
- 前端先从候选源码构建Web SDK，然后Console/Portal各自类型检查和构建。仅复用已安装第三方node_modules，私有overlay把所有工作区包指向候选；TypeScript paths显式指候选SDK，额外记录SDK实际解析位置。Vite对每个构建模块做realpath来源审计，工作区SDK/src或dist回退均导致失败。候选pnpm-lock必须与所复用依赖的安装工作区一致；不执行pnpm install或任意package script。
- 所有阶段后再次校验全部原始候选文件SHA，构建生成的dist/overlay仅存在私有临时目录；成功或失败都清理本轮临时资源。日志和结果在指定报告旁单独保留，不混入固定候选造成自指。

## 使用

```bash
.venv/bin/python scripts/verify_r2_candidate.py \
  --archive docs/evidence/r2-next-20261105/candidate-output.tar.gz \
  --manifest docs/evidence/r2-next-20261105/candidate-output.json \
  --dependencies-root /Users/mahansen/Work/ai-platform/ai-capability-platform \
  --output-report docs/evidence/r2-next-20261105/candidate-reproduction.json
```

默认运行解压/hash/依赖版本/导入证明、冷迁移/init_db、核心测试、候选SDK及双端类型/构建。`--skip-build`保留前述后端阶段；`--core-only`只跑解压/导入/核心，跳过冷迁移与构建；`--verify-only`只做解压/依赖版本/导入验证，可用于尚无新核心文件的历史input。分阶段结果会明确`build_skipped`，不能冒充完整构建验收。

入口先将archive、manifest、dependencies-root、output-report及logs规范化为expanduser/resolve绝对路径，绑定调用者原cwd；子进程切换到候选cwd后不会把审计/构建图写到候选树。相对output-report也按原调用目录解释，已新增实际子进程回归。

报告目录须为新路径（不覆盖历史日志）。各阶段argv/cwd/耗时/退出码、来源证明、安装依赖版本、构建module graph与输出摘要均保留。自有子进程单独进程组，超时只停止该组，不操作共享服务。

## 工具自身验证

- 安全单测 **32通过**：路径/深度长度上限/链接/特殊成员/重复/缺多/hash/大小/已有目标/重复manifest键/环境凭据不继承、SDK overlay指候选、workspace package名不能逃逸、模块来源逃逸使核心验收失败、验证器自身源码必须匹配候选。
- Ruff/format/mypy通过。
- 历史candidate-input：1046文件逐SHA与archive SHA通过，三核心模块导入来自私有解压源码，原文件未变、临时目录已清理。
- 用历史input单独验证构建工具：候选Web SDK、Console/Portal类型与构建都通过，SDK解析与三个module graph来源审计通过。此项仅验证工具可用性，不算最新output产品验收。

上述证据在`docs/evidence/r2-next-candidate-reproduction-20261106/`。最终output验收以外部`candidate-reproduction.json`的固定archive/manifest摘要、各阶段结果和`temporary_resources_removed`为准；此说明先固定进入候选，避免把候选最终hash再写回自身形成循环。未生成最终output或未完成默认全部阶段时，不计完整候选复现通过。

边界：复用当前已安装依赖并记录版本，不声称可离线重装整套依赖或实现操作系统级网络沙箱；这里只运行受信固定项目源码与明确合成测试。原型和迁移/接口/质量闭环的业务验收仍由主agent统一结论，不以工具安全单测数替代Console39项完成度。


## 首轮output复现失败及工具修复

首轮固定output的hash、导入来源、Runtime0017/Console0010冷迁移与init_db已通过；核心测试body达100%，但sessionfinish写来源审计时将相对output-report解释为候选cwd，FileNotFoundError导致整体FAIL，构建尚未开始。首轮`candidate-reproduction.json`和日志及原archive全部保留，未修改/覆盖。

修复仅规范化验证工具的路径参数，不改应用源码；新增回归从相对output-report启动，分别实际在候选cwd运行子进程写audit与解析后的Vite graph，断言两者都是绝对路径且落原cwd的外部evidence、绝不落候选树。工具重新固定到新的final候选后，以新的`candidate-reproduction-final.json`记录全流程结果，不将首轮失败隐藏成通过。
