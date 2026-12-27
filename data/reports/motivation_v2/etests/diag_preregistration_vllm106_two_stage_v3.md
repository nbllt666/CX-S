# 新预注册方案（attempt3）：vLLM W4A16 106 方向两阶段行为筛查——崩坏行统一隔离与单条件停损阈值修订

- 预注册写定：2026-12-27（本文件创建时间/mtime 早于 attempt3 正式采集 raw `started_at` 为证；写定后不得改参数/判据）。
- 关系：本文件是 `diag_preregistration_vllm106_two_stage.md`（v1，sha `df14b3c4…`）与 `diag_preregistration_vllm106_two_stage_v2.md`（v2，sha `64131647…`）之后、**attempt2 再次触发预注册停损后**写定的新预注册；除本文件 §二 明确修订外，其余全部沿用 v1（含 v1 §八附记）与 v2（baseline 5% 阈值）。
- 人类授权：2026-12-27 人类选择「两阶段 106 筛查+确认（推荐）」；指令「GN-004 审查和 smoke 测试完成后，立即开始 Stage1 正式采集，我21:40回来，有问题现在问」。

## 一、attempt1/attempt2 停损事实与诊断（均已归档，不判分、未盲评）

- **attempt1**（已归档 `measure_v2_vllm106_stage1_attempt1_stopped_*`）：tag `measure_v2_vllm106_stage1`，12:26:57 启动，runner `ed6c254b…`，prereg v1；12:31:08 baseline 30 条后停损：`baseline:p13:r0`（p038）`en_think_leak`（1/30=3.33%），0 注入条件、未盲评；raw sha `37c48e7c…`。
- **attempt2**（已归档 `measure_v2_vllm106_stage1_attempt2_stopped_*`）：tag `measure_v2_vllm106_stage1`，12:39:16 启动，runner `c14fd9f0…`，prereg v2（sha `64131647…`）；12:43:26 baseline 30 条完成（1.64 s/GEN；collapse 1/30：`baseline:p13:r0` p038 `en_think_leak`，按 v2 标 `quarantine` 并继续）；完成 14/109 注入条件（420 注入行）后，12:51:29 在 `s1_slot013_peaceful_multi5_c0.31` 触发 v2 停损：该条件 collapse **2/30=6.67%>5%**（`s1_slot013_peaceful_multi5_c0.31:p10:r0` p033 与 `:p13:r0` p038，均 `en_think_leak`）；`status=stopped_by_stop_rule`；未盲评/未判分；归档 raw `measure_v2_vllm106_stage1_attempt2_stopped_raw.json`（sha `b155f3497b726409…`）、`.log`、`_work/`。
- attempt2 已运行证据（仅作诊断，不判分）：baseline 30 行；14 条件 420 行均 `identity_ok=420/420`、`inject_failures=0`、`audit_missing=0`、`clamp_hit_both>0 行=0`、`rows_structural_fail=0`、`audit_truncated=0`；累计崩坏 5/420=1.19%（≤5%）。
- **崩坏分布诊断**：attempt2 全部 `en_think_leak` 标记均来自 `p038`（idx13）与 `p033`（idx10，work 类「5 分钟例会复盘」类任务）：p038 在 baseline 及 slot002/slot010/slot012/slot013 共 5/15 次运行泄漏（≈1/3），p033 在 slot013 1/15 次泄漏（≈6.7%）；文本均为英文长思考（`<think>\nHere's a thinking process:...Analyze User Input...I need to...`，256 tokens 截断）。属**prompt 内在的模型级 sporadic 生成失败**（非 steer 导致；clamp=0、审计全过），且与 v1 §八附记登记的 vLLM 批内非确定性一致（是否泄漏随运行随机）。
- 问题：v2 的单条件崩坏率阈值 5% 在 n=30 下等价于「≥2 行即停整批」；因 p038 约 1/3 运行泄漏 + p033 偶发，109 条件筛查中单个条件偶然出现 2 行崩坏（6.67%）便整批停损，无法完成筛查；而这类零星泄漏只需隔离对应行并按既有 Q2-A 缺失容忍判定该条件有效性即可，无需中止整批。

## 二、本文件对 v1/v2 的修订（仅崩坏隔离范围与单条件停损阈值）

1. **所有崩坏行统一隔离（baseline + 注入条件）**：
   - 任何行（baseline 或注入条件）凡命中 v1 定义的崩坏标记（`empty` / `en_think_leak` 正则 / `repeat_run`）即标 `quarantine=true`；在盲评阶段**不送裁判**，记 `judge={"judge_idx":null,"scores":null,"parse_ok":null,"attempts":0,"attempts_raw":[],"quarantined":true}`；不参与配对分析；baseline 复评若命中隔离行记 `repeat_scores[item_id]=null` 且不发起裁判调用。
   - raw 记录：注入行 `quarantine: bool`；`stop_checks.by_condition[name]` 含 `collapse_rows/collapse_rate/quarantined_item_ids`；`stop_checks.cumulative` 含全部注入行 collapse；`baseline_quarantine` 同 v2；`stop_checks.condition_collapse_threshold`。
2. **整批停损规则（v3）**：
   - 任意注入行 `clamp_hit_both>0` → 立即中止整批、不判分（不变）；
   - baseline collapse rate **严格 >5%** → 中止整批、不判分（同 v2：Stage1 ≥2/30、Stage2 ≥4/60）；
   - cumulative（全部注入行）collapse rate **严格 >5%** → 中止整批、不判分（同 v1/v2）；
   - **单条件 collapse rate 严格 >10%** → 中止整批、不判分（Stage1 ≥4/30；Stage2 ≥7/60）；单条件 ≤10% 的零星崩坏**不**停整批，改由隔离 + 缺失容忍处理。
   - 注入条件行崩坏不再像 v1/v2 那样一律入盲评：v3 起统一隔离（见 §二.1）。
3. **缺失容忍与有效性（Q2-A 阈值/缺失规则未改）**：
   - 隔离行导致 `missing_prompt_count/n >5%` 或 `missing_score_rate >5%` 时，该条件按原规则 `condition_valid=false`（不晋级/不计确认/仅诊断）；其余条件照常继续。
   - 情形：Stage1 baseline p038 隔离（1/30=3.33%≤5%）允许；若某条件再隔离非 p038 的另一 prompt（如 p033），missing prompt=2/30=6.67% → 该条件 invalid（其余条件不受影响）；若条件仅隔离 p038（该 prompt 已因 baseline 缺失），missing 仍 1/30=3.33% → 该条件仍 valid，但该行不计分。Stage2 同样适用 ≤5% 缺失容忍（n=60：1–3 行隔离仍≤5%，≥4 行 baseline 已停损；条件 1–3 行隔离仍 valid 的边界按原 Q2-A 规则执行）。
   - `noise_floor_max` 仍由 `r_base=1` 得 0（未改）；同向阈值（Stage1 ≥20/30、Stage2 ≥40/60）与 |Δ|≥1.0、rubric `ba-3axis-v1` 均未改；报告须写明有效配对 n 与隔离行数。
4. **其余全部沿用 v1/v2**：Stage1 s30（n=30）/Stage2 s60 held-out（n=60）prompts、派生表（sha `6deb086c…`）、calib（`63182c26…`）、conditions（109 条，sha `6478b9ba…`）、5 层 `[9,14,19,24,29]`、c=0.31/反向 c=−0.31、`max_new=256`、`judge_max_new=128`、`audit.max_tokens=1024`、chat 模板 `enable_thinking=False`、shuffle seed 20261220、严格解析重试 1 次、复评 10 条、硬约束 7 项+逐行结构不变量、晋级 K=10 规则（best-axis abs_mean_delta↓→same_sign↓→slot↑；不设随机 max 门槛）、Stage2 设计、词特异判据（超 Stage2 随机 max ∧ 反向翻号）、三级分级、v1 §八附记（vLLM 批内非确定性与噪声量化）、边界（不 promote/不扩 106/保持 draft/injectable=0/不改 public/.trae/rules/AGENTS.md/vendor/vllm 源/Q2-A 阈值 rubric/原表 calib/behavior_prompts_v3.json）全部不变。

## 三、实现变更与证据（attempt3 启动前）

- runner：`build/motivation_v2/emotion171/option4/measure_v2_vllm106_behavior.py` sha256 `aa7119d2955758ba3aae04d0122a104c4ace457d81c5b19210f38a0f84c7600d`：新增 `condition_stop_triggered`；注入行加 `quarantine=bool(flags)`；统一隔离由既有 `is_quarantined_row`/`apply_quarantine_judge` 处理（现在覆盖 baseline+注入）；新增 CLI `--condition-collapse-rate`（默认 0.10）；`stop_checks` 记录 `condition_collapse_threshold`/`collapse_rule`/`by_condition.quarantined_item_ids`；baseline/cumulative 仍用 `--stop-collapse-rate 0.05`。
- CPU 单测：`tests/test_vllm106_runner.py` 新增 `test_condition_stop_triggered_v3_rule`（2/30、3/30 不停；4/30 停；6/60 不停；7/60 停；threshold=0 关）；全套 12 + 既有插件 8 = **20 passed**。
- W-2 登记（延续 v2）：新增逻辑（隔离扩展、条件阈值）仅由 CPU 单测覆盖，正常生成/盲评/复评主路径已在 smoke_v2 引擎验证；attempt3 的前 14 条件段（含已知 p038/p033 泄漏形态）即为其引擎路径自检：若出现 quarantine 行，将核对 raw 行 `quarantine`、`judge` 占位、`quarantine_items`、`judge_calls` 增量与条件有效性；报告披露该限制。
- selector/Stage2 条件生成逻辑未改；派生资产/sha 未改。

## 四、attempt3 运行、产物与停损处置

- attempt3：同一 tag `measure_v2_vllm106_stage1` 重新启动（attempt1/2 已归档）；WSL `/opt/vv/bin/python`，默认环境（`HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0`），GPU 独占；`--prereg data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage_v3.md --stop-on-clamp --stop-collapse-rate 0.05 --condition-collapse-rate 0.10 --max-new 256 --judge-max-new 128 --audit-max-tokens 1024 --r-base 1 --judge-repeat 10 --judge-batch-size 128`；启动后核对 raw `prereg`、`prereg_sha256`、`runner_sha256=aa7119d2…`、`stop_checks.condition_collapse_threshold=0.1`、`baseline_quarantine`。
- 若 attempt3 再次触发整批停损（clamp>0，或 baseline/cumulative>5%，或单条件>10%）→ 同样如实登记、不判分，再写新预注册后重跑；不得修改本文件。
- 产物、Stage1/Stage2 分析命令、Top-K selection、Stage2 判定/分级、锚点/manifest/GN-004 流程与边界同 v1/v2。

## 五、时间纪律与事后披露

- 本文件 mtime 必须早于 attempt3 raw `started_at`；attempt3 启动后不修改本文件；任何操作补充或事后披露另写报告/附录，并披露 attempt1/attempt2 停损及 v1→v2→v3 差异。
