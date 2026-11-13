# R2执行约束：固定候选复现方法

2026-11-06。沿用既有R0–R9；仅本地合成固定源码、已安装依赖与离线构建，非提交/推送/生产部署。

## 边界

最终候选仅在主agent明确冻结全部源码后capture；此前工作区测试不称固定候选复现。取`git ls-files --cached --others --exclude-standard -z`中的常规源文件，保留现有未提交修改。前批19历史desktop诊断脚本保留原位但排除；ignored证据、依赖、运行数据库和构建输出不入源码包。

动态交付索引PROJECT_STATUS.md、docs/status/project-state.json与本批最终报告docs/status/r2-execution-acceptance-20261106.md排除以避免报告/源码归档自指，由主agent在最终验收中另记摘要；其他设计基线、测试和静态专项报告随代码固定。

每个文件SHA256、归档SHA256、HEAD/branch、排除项及与前批1080文件差异进入candidate-output-final.json。归档后重新读工作区摘要确认capture期间未变；验证器从独立临时目录解压，只复用依赖，拒绝导入可变工作区第一方源码。

## 可复现命令

```sh
.venv/bin/python scripts/verify_r2_candidate.py \
  --archive docs/evidence/r2-execution-20261106/candidate-output-final.tar.gz \
  --manifest docs/evidence/r2-execution-20261106/candidate-output-final.json \
  --dependencies-root . \
  --output-report docs/evidence/r2-execution-20261106/candidate-reproduction-final.json
```

不传skip-build/core-only。验证器源码本身必须匹配候选清单；归档只作数据，不从manifest运行任意命令。

## 验证范围

- 19核心测试文件：前批11保持；新增Agent并发、严格输出Schema、分区预算共享契约3项；真实工作台/A2A/隔离评测回执3文件；Console执行约束保存/发布/调试1文件；原S7状态/冷迁移0018结构检查1文件。新入口固定源码上重跑，不把工作区日志直接当固定候选证据。
- Python导入与pytest来源审计，工作区逃逸必须0；验证后所有候选源摘要仍一致。
- Runtime0018/Console0010_agent_revision分别执行CLI空库upgrade head与空库init_db，检查来源与迁移head一致。预冻结当前工作区已验证新guard/policy列和Agent状态索引，证据cold-start-preparation.json；最终仍在解压候选重新验证。
- SDK Web构建，再做Console/Portal类型检查和构建；SDK解析与Vite模块图必须来自解压候选，无工作区源回退。
- 工具安全32项测试；危险路径/链接/缺失或额外文件/错误摘要/来源逃逸/相对输出目录均拒绝或有回归覆盖。
- 所有临时数据库、工作区和依赖overlay随TemporaryDirectory回收；无安装依赖、无外部业务/模型调用或新长期服务。

最终状态、文件数量、测试数、SHA256、构建与清理结果以`docs/evidence/r2-execution-20261106/candidate-reproduction-final.json`及统一验收报告为准。若失败则保留首次失败产物，修复源码后必须重新冻结；禁止在旧包上换测试结果宣称一致。

## 迁移回归校正

本批组合Runtime首次回归发现两个原S7用例仍硬编码0017。已将函数/CLI及MySQL分支期望升级为0018，保留原表、旧Run回填/租约/状态断言，增加guard/policy主键与列、nonnull及tenant/Agent/state索引精确列核对；旧库upgrade head/downgrade路径也核验新增结构出现/清理。

定向S7状态文件19通过、2项MySQL环境跳过；候选工具安全32通过，合并日志`docs/evidence/r2-execution-20261106/state-migration-and-candidate-safety.log`。此为源修复后的受影响回归；全量及最终固定候选结果由主agent独立记录，不将有失败的全量日志覆盖成成功。
