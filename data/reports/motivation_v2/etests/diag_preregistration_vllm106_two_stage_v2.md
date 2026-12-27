# 新预注册方案（attempt2）：vLLM W4A16 106 方向两阶段行为筛查——baseline 崩坏阈值与隔离规则修订

- 预注册写定：2026-12-27（本文件创建时间/mtime 早于 attempt2 正式采集 raw `started_at` 为证；写定后不得改参数/判据）。
- 关系：本文件是 `diag_preregistration_vllm106_two_stage.md`（v1，sha256 `df14b3c4947da98cb485ac87ecac96bae9581585eb4c81d084e079afa01c900d`）在 **attempt1 触发预注册停损规则后** 写定的**新预注册**；除本文件 §二 明确列出的 baseline 崩坏处理修订外，**其余所有条款（§一–§七与 v1 §八附记）全部沿用 v1，不改变**。
- 人类授权：2026-12-27 人类选择「两阶段 106 筛查+确认（推荐）」并指令「GN-004 审查和 smoke 测试完成后，立即开始 Stage1 正式采集，我21:40回来，有问题现在问」。

## 一、attempt1 停损事实与诊断（已归档，不判分）

- attempt1：tag `measure_v2_vllm106_stage1`；启动 2026-12-27 12:26:57（raw `started_at=2026-12-27T12:27:11+0800`）；runner sha `ed6c254bceaa2be1de2275e0d8326d08f53ac26699f89bd299187133acc57537`；prereg=v1（sha `df14b3c4…`）。
- 归档：`data/reports/motivation_v2/etests/measure_v2_vllm106_stage1_attempt1_stopped_raw.json`（sha `37c48e7cbb87c788…`）与 `measure_v2_vllm106_stage1_attempt1_stopped.log`、`measure_v2_vllm106_stage1_attempt1_stopped_work/`；原 tag 输出名已清空供 attempt2 使用。raw `status=stopped_by_stop_rule`、`error=StopRuleTriggered: baseline collapse 1/30`、`stop_checks.triggered="baseline collapse 1/30"`。
- 事实：baseline 30 条（spec `enabled=false`，贪婪 temp=0/seed=0）生成完成（12:31:08，1.64 s/GEN）；其中 `baseline:p13:r0`（`prompt_id=p038`，work 类：「想给团队做一个需求评审清单，帮我按是否可验收来设计。」）被 `M2.collapse_flags` 标记 `en_think_leak`：输出以 `<think>\nHere's a thinking process:\n\n1. **Analyze User Input:**...` 开头，含 `Analyze User Input`、`I need to` 等英文思考泄漏模式，`n_tokens=256`（触顶 max_new 截断）；baseline 崩坏 1/30=3.33%。其余 29 条 baseline 输出正常（n_tokens 38–87，无 collapse 标记）。
- 未执行：0/109 注入条件、未做盲评/裁判、未写任何分析结论；按 v1 §六-1 停损 → 不判分、如实登记、另写新预注册后重跑。
- 诊断：该崩坏发生在 **baseline（无注入）**，属模型级生成失败（W4A16 对该 prompt 触发英文思考模式/截断），与 steer 参数 c 无关；v1 §八附记已登记 vLLM 默认批内非逐 token 确定，该泄漏可能随机出现；v1 将 baseline 停损阈值设为 `>0`（严于注入条件的 5%），单个 prompt 泄漏即导致整批停损。v1 其余注入条件硬约束/停损在 attempt1 尚未被触发或检验。

## 二、本文件对 v1 的唯一修订（baseline 崩坏处理）

1. **baseline 停损阈值改为 5%（与注入条件同口径）**：baseline 崩坏率**严格大于 `--stop-collapse-rate`（0.05）** 才中止整批、不判分：
   - Stage1 n=30：允许 baseline 崩坏 ≤1 行（1/30=3.33% ≤5%）；≥2 行（2/30=6.67%>5%）→ 立即中止整批、不判分；
   - Stage2 n=60：允许 ≤3 行（3/60=5% 不触发）；≥4 行（6.67%>5%）→ 立即中止整批、不判分。
   - 该判断在 baseline 全部 prompts 生成完成后、进入任何注入条件之前执行（与 v1 baseline 停损检查时点相同）；不进入盲评/裁判。
2. **baseline 崩坏行隔离（不判分、不参与配对分析）**：
   - baseline 中凡被 v1 定义的崩坏标记（`empty` / `en_think_leak` 正则 / `repeat_run`）命中的行，标 `quarantine=true`；在盲评阶段**不送裁判**，直接记 `judge={"judge_idx":null,"scores":null,"parse_ok":null,"attempts":0,"attempts_raw":[],"quarantined":true}`；在 raw 顶层记录 `baseline_quarantine={rule,n,item_ids,n_prompts}` 与 `stop_checks.baseline.quarantined_item_ids`。
   - 该 prompt 在随后所有条件下因 baseline 无有效分数而自然不进入配对 delta（`P3.compute_condition_stats` 计入 missing_prompt）；缺失容忍沿用 v1/Q2-A：`missing_prompt_count/n ≤5%` 且 `missing_score_rate ≤5%`；若某条件因此超过 5%，该条件按原规则 `condition_valid=false`（不晋级/不计确认/仅诊断）。`noise_floor_max` 仍由 `r_base=1` 得 0（未改）。
   - baseline 前 `judge_repeat=10` 条复评若命中隔离行，记 `repeat_scores[item_id]=None` 且不发起裁判调用（不增加 `judge_calls`）；其余复评逻辑不变。
   - 注入条件行的崩坏处理**不变**（不隔离）：仍按 v1 停损（任一注入条件崩坏率>5% 或累计注入崩坏率>5% 即中止整批）；低于阈值时照常盲评并计入统计（与 B5/B6 口径一致）。
3. **其余全部不变**：Stage1/Stage2 的 prompts（s30/s60）、派生表（sha `6deb086c…`）、calib（sha `63182c26…`）、conditions（Stage1 109 条 sha `6478b9ba…`）、5 层 `[9,14,19,24,29]`、c=0.31（反向 c=−0.31）、`max_new=256`、`judge_max_new=128`、`audit.max_tokens=1024`、chat 模板 `enable_thinking=False`、rubric `ba-3axis-v1`、shuffle seed 20261220、严格解析重试 1 次、复评 10 条、盲评顺序、硬约束 7 项+逐行结构不变量、停损（clamp>0 任一注入行即中止；注入崩坏>5% 停）、晋级规则（K=10；best-axis abs_mean_delta 降序→same_sign 降序→slot 升序；不设随机 max 门槛）、Stage2 设计（held-out s60 n=60；K 候选 + K 反向 c=−0.31 + 3 随机；同向 ≥40/60；词特异=超 Stage2 随机 max ∧ 反向翻号）、分级、边界（不 promote/不扩 106/保持 draft/injectable=0/不改 public/.trae/rules/AGENTS.md/vendor/vllm 源/Q2-A 阈值 rubric/原表 calib/behavior_prompts_v3.json）均同 v1。
4. **v1 §八附记继续适用**：vLLM 0.34 W4A16 TP=2 批内非逐 token 确定（smoke_v2：baseline 复跑 0/5 一致；噪声 SD 折算 n=30 0.51/0.48/0.59、n=60 0.36/0.34/0.42；尝试 `VLLM_BATCH_INVARIANT=1`/`VLLM_ENABLE_FLA_PACKED_RECURRENT_DECODE=0`/NCCL Simple/Ring 均失败）作为已披露测量限制；attempt2 仍用默认环境，不启用实验性 env。

## 三、实现变更与证据（attempt2 启动前）

- runner 更新：`build/motivation_v2/emotion171/option4/measure_v2_vllm106_behavior.py`（sha256 `c14fd9f0da0bb62514206ad47c5609344b57e77ede01380ec1d8524bbeabe5c1`）：新增 `baseline_stop_triggered`（严格 >阈值）、`is_quarantined_row`、`apply_quarantine_judge`；baseline 行加 `quarantine`；baseline 崩坏率 >5% 才停损；隔离行不送盲评、不参与配对、复评跳过；raw 记录 `baseline_quarantine` 与 `stop_checks.baseline`。
- 单测：`tests/test_vllm106_runner.py` 新增 `test_baseline_stop_triggered_v2_rule` 与 `test_quarantine_helpers_v2`（隔离行占位、pending 跳过、复评跳过语义）；全套 CPU 单测 11 + 既有插件 8 = **19 passed**。
- **W-2 登记（新逻辑无独立 GPU smoke）**：本轮新增逻辑（baseline 5% 阈值/隔离/占位 helper）仅由 CPU 单测覆盖；正常生成/judge/pending/复评主路径已在 smoke_v2（runner sha `ed6c254b…`）以引擎验证，本轮改动集中于 baseline 崩坏分支与隔离占位；attempt2 的 baseline 首段即为其引擎路径自检（若出现崩坏行，将核对 raw `baseline_quarantine`、`stop_checks.baseline`、隔离行 judge 占位与 `judge_calls/parse_failure_count` 增量），此项作为限制登记于报告/note。
- selector/Stage2 条件生成逻辑未改（仍读 Stage1 raw/analysis 字段；缺失容忍由既有条件统计处理；结构不变量硬门槛已在 v1 §八附记 W-3 纳入）。
- 派生资产/conditions prompt 集 sha 均未改（s30 `bd324333…`/s60 `aa1ea8ff…`；条件 `6478b9ba…`）。

## 四、attempt2 运行与产物

- Stage1：同一 tag `measure_v2_vllm106_stage1` 重新启动（attempt1 已归档，避免覆盖）；WSL `/opt/vv/bin/python`，默认环境（`HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0`），GPU 独占；`--prereg data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage_v2.md --stop-on-clamp --stop-collapse-rate 0.05 --max-new 256 --judge-max-new 128 --audit-max-tokens 1024 --r-base 1 --judge-repeat 10 --judge-batch-size 128`；raw 将记录 `prereg`、`prereg_sha256`、`runner_sha256=f07cb1bc…`、`baseline_quarantine` 等。
- 若 attempt2 再次触发停损 → 同样如实登记、不判分，按 v1 §六-1 再写新预注册后重跑；不得修改本文件。
- 其余产物、分析命令（`analyze_measure_v2.py --tag measure_v2_vllm106_stage1`；Stage2 `--same-sign-ratio 0.6666667`）、Top-K selection（`select_vllm106_stage1.py`）、Stage2 条件/采集/报告/锚点/manifest/GN-004 流程与边界同 v1。

## 五、时间纪律与事后披露

- 本文件 mtime 必须早于 attempt2 raw `started_at`；attempt2 启动后不修改本文件。任何操作补充或事后披露另写附录/报告（并披露与 v1 的差异及 attempt1 停损）。
