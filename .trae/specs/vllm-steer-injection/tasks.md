# Tasks：vLLM W4A16 层残差注入插件（vllm-steer-injection）

- 状态：**已闭合**（T0–T6 全部闭合；GN-004 终审 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` 警示放行；2026-12-27 11:02 更新）。T0：初审 `1368ce60-…` / 复审 `47aead47-…` 均警示放行。

## 任务清单（含闭合判据 / 依赖 / 回退）

| ID | Task | 依赖 | 闭合判据（可验证） | 失败回退 |
|---|---|---|---|---|
| T0 | spec 三件套 + 变更文档写定 + GN-004 初审 + W 修订 + 完整复审 | — | `spec.md/tasks.md/checklist.md` 存在；GN-004 初审已回填（`1368ce60-...`，警示放行）；W-1..W-9 修订落盘；复审结论已回填（无阻断） | 修订三件套后完整复审 |
| T1 | 纯逻辑参考镜像 + CPU 单测 | T0 | `tests/test_vllm_steer_ref.py` 存在且 `C:\Python314\python.exe -m pytest -q tests/test_vllm_steer_ref.py` PASS（日志留存）✅ 8 passed（10:54，含 inert 桩验证） | 修参考实现至对齐 `cx_steer.scalar.compose_step` |
| T2 | `vllm_steer_hook.py` 插件 + dist-info（可删） | T0 | 文件存在、语法/静态检查过；entry_points 可读；无 env 时 `register()` inert（CPU 桩验证不 patch）；记录 dist-info sha ✅ hook sha `20744bbd…`；dist-info METADATA `545eb143…` / entry_points `5d9d75f8…`；inert 通过 | 删除 dist-info 恢复 / 修插件 |
| T3 | W4A16 标定残差捕获（124 probes） | T2 | `/opt/vv/bin/python vllm_steer_calibrate.py --mode capture` 完成；124/124 npz 无缺失；`capture_manifest.json` 记录 sha ✅ 124/124 missing=0 bad=0（211.3s；manifest sha `481ce912…`） | 重跑 capture（先清理 capture_dir） |
| T4 | W4A16 calib 统计 + vLLM 表 + 诊断 | T3 | `vllm_w4a16_calib/calib.json` + `steer_vectors_loadable_full106_contrast_multi_vllm_w4a16.json` 生成；c=0.31 五层 α/σ<3；axis unit norm≈1；报告含 vs GGUF 对照 ✅ calib sha `63182c26…`；表 sha `4b0acfc6…` directions_equal=true；α/σ=2.52/2.08/2.48/2.27/2.59 | 修统计脚本重算；若 α/σ≥3 → L3 上报 |
| T5 | `vllm_steer_verify.py` GPU 验证（a–f） | T2,T4 | `vllm_steer_verify.{json,md}` 存在；(a)–(f) verdict 逐项记录（(d) 用 `alpha_abs<0`；`speculative_config` 非 None→FAIL；(f) 先停 vLLM、同 `audit.max_tokens=1024`、只比结构不变量）；不把 FAIL 改写为 PASS ✅ `all_pass=true`（7/7 PASS；json sha `fab81dd9…`） | 定位失败项→修复→整段重跑 |
| T6 | 报告、锚点、manifest、GN-004 终审 | T5 | 报告 md；note/spec/documents/acceptance/manifest 同步；`check_public_contracts` PASS；无遗留进程；GN-004 终审结论回填 ✅ 报告 `vllm_steer_plugin_report_20261227.md`；manifest 231/231；public PASS；终审 `60a9ddc9-…` 警示放行（W-1..W-11 已处置/登记） | 修 W→复审 |

## 检查点

- CP-1（T0 后）：GN-004 初审（阻断→修复→完整复审；警示放行→W 处置后继续）。
- CP-2（T2 后）：代码/插件静态检查 + inert 桩验证 + `/opt/vv` 变更清单（仅新增 dist-info 两文件）。
- CP-3（T4 后）：标定数值诊断（含 α/σ 边界与 GGUF 对照）。
- CP-4（T5 后）：verify verdict 全项核对（json、md 与日志一致）。
- CP-5（T6 后）：GN-004 终审（交付前）。

## 约束与禁区

- 不修改 `public/`、`.trae/rules/`、`AGENTS.md`、`vendor/`、strata 引擎二进制/源码、`/opt/vv` 内 vllm 源文件。
- 不 promote、不扩 106、不跑 106 行为批；不改 Q2-A 阈值/rubric。
- GPU 采集/验证期间禁止并发运行其他引擎/GPU 测试（B3 OOM 教训）；每次 GPU 运行前 `nvidia-smi` 确认空闲。

## Subagent 执行台账（与 spec.md §六 同步）

| 阶段标签 | [P]组 | subagent_type | description / purpose | actual agent id（source=`Agent ID:`） | 预期产物 | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|---|
| T0-SPEC-GN004 | — | GN-004 | description=GN-004 spec 初审；purpose=spec 交付前闸门 | `1368ce60-c285-4051-9421-588f93d238a8` | 初审结论：警示放行（W-1..W-9） | `checklist.md` §A + `current-note.md` | T0 初稿 | 已完成 |
| T0-SPEC-GN004-R2 | — | GN-004 | description=GN-004 spec 完整复审；purpose=W 修订后判据变更复审 | `47aead47-eabe-4096-af9f-f139814062e4`（previous_id=`1368ce60-c285-4051-9421-588f93d238a8`，retry_count=1，failure_reason=W-1..W-4 判据变更） | 复审结论：警示放行（W-new1..3 已处置） | `checklist.md` §A + `current-note.md` | T0 修订稿 | 已完成 |
| T1–T6-IMPL | — | 主线程（非subagent） | description=T1–T6；purpose=插件/标定/验证/收尾 | 主线程（非subagent） | 插件/calib/verify/测试/报告/锚点 | `spec.md` §五 | 已完成检查点 | 已完成（T1–T6 全部闭合） |
| T6-FINAL-GN004 | — | GN-004 | description=GN-004 终审；purpose=交付前独立复核 | `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee`（source=`Agent ID:` 系统提示） | 终审结论：警示放行（无阻断/SOFT_BLOCK；W-1..W-11 已处置/登记） | `checklist.md` §F + `current-note.md` | T6 锚点齐全态 | 已完成 |
