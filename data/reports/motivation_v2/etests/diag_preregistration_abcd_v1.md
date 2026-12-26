# 预注册方案：ABCD 联合覆盖实验 v1（构向 × 测量 × 注入 × 工程口径）

- 预注册时间：2026-12-26（在 ABCD 数据采集之前写定；2×2 诊断数据/mtime 早于本文件）
- 人类依据：
  - 2026-12-20 裁决补充：当前归因为「构向口径 × 测量口径错配」；106 方向保持 `draft`，不改 Q2-A 阈值、不 promote、不扩全量。
  - 2026-12-20 收工指令：「下次 ABCD 一起改，火力覆盖（保证速度与成功率）」。
  - 2026-12-26 AskUserQuestion 确认：**先跑完 2×2 再启动 ABCD 联合覆盖**；**B 保留 Q2-A 主判据，新增行为任务/辅助指标**。
- 本实验定位：探索性联合覆盖（非生产 promote）；在 3 词上同时改动 A/B/C/D 四类变量，搜索能达到 Q2-A（|Δ|≥1.0 且同向≥20/30）的配置；不移动阈值/评审口径。

## 一、ABCD 四类改动（全部同时生效于主候选）

- **A 构向口径**（复用 2×2 的 Q4 同精度 dump，按 engine layers 9/14/19/24/29 逐层计算方向）：
  - `A_best`：按 2×2 行为验收每词 best |Δ| 最大的 cell；若该词最高 best |Δ| < 0.40（噪声区）或无结果，则按预注册回退到 `decision_thinking`；实际选定写入 `abcd_conditions_v1.json` 的 `chosen_a`。
  - `A_fusion_all`：4 个 cell（rp_off / rp_thinking / decision_off / decision_thinking）逐层单位方向平均后再归一化（降低单 cell 噪声/选择偏差）。
- **B 测量与验收口径**：
  - 主判据仍为 `ba-3axis-v1` Q2-A（30 条原 prompt、baseline 复用 pilot3 90、`|mean_delta|≥1.0` ∧ 同向≥20/30 ∧ 缺失≤5% ∧ 至少 1 轴；硬约束同前）；**阈值/rubric 不变**。
  - 新增辅助行为任务（不参与 pass/fail）：`abcd_behavior_forcedchoice_v1.json`（12 条真实决策情境，A 回避/等待=0，B 折中/沟通=1，C 直接/推进=2；规则解析选项）与 `abcd_behavior_open_v1.json`（同 12 情境开放式，沿用既有 ba-3axis-v1 裁判）；只对主验收排名 top 4 条件（按 best |Δ|）运行，并报告 baseline vs 注入差异。
- **C 注入递送/机制**（表 `steer_vectors_loadable_abcd.json`；units 同 `t7_inject.build_unit` 公式、g=1.0、per-layer calib）：
  - `L19_c0.3`：单层 layer19 c=0.3（标准对照）。
  - `multi5_c0.2` / `multi5_c0.3` / `multi5_c0.5`：layers 9,14,19,24,29 每层各 1 unit，c 分别 0.2/0.3/0.5。
  - `multi5_late_c0.2`：layers 24,29,34,36,39（含晚期层；Q4 同精度方向，仅 Q4 无 BF16 交差）每层 c=0.2。
- **D 其他工程口径**：
  - 方向全部取自 Q4 GGUF 同精度 probe dump（与注入引擎同权重/同精度），不使用 BF16 方向；逐层 BF16 交差核对结果记录（见 `abcd_directions_stats.json`：5 个已核对层均值约 0.999、min ≥0.9975）。
  - 辅助 B 任务使用 chat 模板（`enable_thinking=False`）；主验收保持既有 raw prompt 协议以与 pilot3 baseline 可比。
  - 注入引擎 `strata-q36 --mtp 0`（MTP 关闭）；本实验不使用 vLLM；记录 `engine_argv`、table sha、`speculative_config` 不适用。

## 二、条件网格与样本量

- 词：`angry` / `jealous` / `happy`（3 词）。
- 主验收条件：3 词 × 2 A 变体（best / fusion_all）× 5 C 配置 = **30 条件**；每条件 30 prompt × R_inj=1（360? = 30×30=900 注入 GEN + 900 裁判 GEN = **1,800 GEN**，单引擎约 100 min）。
- 方向表 slots：242–253 = 3 词×4 cell（逐层 9/14/19/24/29/34/36/39 非零）；230–235 = fusion_all/fusion_dec；`status=draft_diag_abcd`、`test_only=true`、`warning` 注明不得生产使用。
- 不修改 `public/`、catalog/registration/calibration、既有 106 方向表；不 promote；不扩到 106 词。

## 三、主判据与分支

- **主判据（不变）**：任一条件 Q2-A `condition_passed=true` 且全部硬约束（identity_ok 全 True、inject_failures 0、audit_missing 0、judge 无 steer_audit、归零 `units=0`、parse failure<5%）→ 实验 `pass=true`。
- 成功处置：只作为候选信号；**不自动 promote、不扩全量**；需另行预注册未见词/新 prompt 确认实验 + 人工审查后再谈。
- 未达处置：仍不移动阈值；报告 30 条件分布、A/C 对比、辅助任务读数；产品退路按人类裁决处理（本实验不自动启动）。
- 多重比较声明：30 条件探索性覆盖，best 需看幅度/同向与是否可复现；若出现 pass 但为单点，优先做 R_inj=2 复测确认（预注册：对 best 1–2 条件做 R_inj=2，30 prompt ×2=60 注入 + 60 裁判 = 120 GEN，硬约束不变）。
- 附加报告（不改判据）：按轴分布、best |Δ|/同向、质量（长度/空输出）、A_best vs A_fusion、单层 vs 多层 vs 晚层、以及辅助 forced-choice/open 任务差异。

## 四、产物与可复现

- 方向/表：`data/generated/emotion171/option4/{abcd_directions.npz,steer_vectors_loadable_abcd.json}`；统计 `etests/abcd_directions_stats.json`。
- 条件：`data/reports/motivation_v2/etests/abcd_conditions_v1.json`（由 `build_abcd_conditions.py` 生成，记录 `chosen_a`）。
- 主验收：`etests/abcd_v1{,_raw}.json`、`abcd_v1.md`、`abcd_v1.log`（`abcd_behavior.py --conditions ... --tag abcd_v1`）。
- 辅助任务：`etests/abcd_v1_aux.{json,md,log}`（`abcd_aux.py`，top 4 条件）。
- 脚本：`build/motivation_v2/emotion171/option4/{build_abcd_table.py,build_abcd_conditions.py,make_abcd_behavior_prompts.py,abcd_behavior.py,abcd_aux.py}`。
- **不修改**：`public/`、catalog/registration/calibration/既有 106 方向；不 promote、不扩全量。

## 五、2×2 已完成读数与 A 选择（2026-12-26 06:54 填定，仍在本实验数据采集之前）

- 2×2 行为验收（`cot_source_2x2_behavior.json`，12 条件、360 注入 + 360 裁判，elapsed 1739.7 s）：`pass=false`、`accepted_conditions=[]`（0/12）；硬约束全过（identity 360/360、failures=0、zero OK、parse 4/364=1.10%）。best：happy_rp_off decision −0.6333（7/30）；其后 jealous_decision_thinking −0.4138（6/30）、jealous_decision_off −0.3929（7/30）；11/12 最佳轴为负 decision（仅 jealous_rp_off 最佳轴 warmth −0.10）。同模型同精度 gate 通过（Q4↔BF16 方向余弦 mean 0.99893 / min 0.99774）。
- 按 §一 规则选 A_best：angry 最佳 0.3448 <0.40 → 回退 `decision_thinking`；jealous 0.4138 → `decision_thinking`；happy 0.6333 → `rp_off`。A_fusion_all 按四 cell 逐层平均。实际选定写入 `abcd_conditions_v1.json`（`chosen_a`）。
- ABCD 条件网格：30 条件（3 词 × {best, fusion_all} × {L19_c0.3, multi5_c0.2, multi5_c0.3, multi5_c0.5, multi5_late_c0.2}）。
