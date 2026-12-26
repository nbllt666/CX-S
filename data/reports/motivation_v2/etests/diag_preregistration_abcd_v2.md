# 预注册方案：ABCD 联合覆盖 Stage 2（替代 A 聚合 + 注入/方向诊断）

- 预注册时间：2026-12-26 08:36（在 Stage 2 数据采集前写定；ABCD v1 已完成）
- 人类依据：2026-12-20 收工指令「下次 ABCD 一起改，火力覆盖（保证速度与成功率）」；2026-12-26 确认先 2×2 再 ABCD、B 保留 Q2-A 主判据+新增行为任务/辅助指标。
- Stage 1（ABCD v1）已完成读数：30 条件（3 词×2 A×5 C）`pass=false`、`accepted=[]`；硬约束全过；best `jealous_best_decision_thinking_multi5_c0.5` decision **−0.7778（9/30）**，次之 angry_fusion_all_multi5_c0.2 −0.7333（10/30）、jealous_fusion_all_multi5_c0.5 −0.7000（8/30）；25/30 条件最佳轴为负 decision；median |Δ|=0.3897；C 聚合：multi5_c0.5 平均 0.4448 / multi5_c0.2 0.4520 / L19_c0.3 0.4095 / multi5_c0.3 0.4264 / late_c0.2 0.2796；A 聚合：fusion_all 平均 0.4117 vs best 0.3932。→ 仍未达 Q2-A（1.0/20-of-30），且负 decision 共性偏移显著。

## 一、Stage 2 目的

在**不新增语料、不改 Q2-A 阈值/rubric、不扩 106 词**前提下，用既有 2×2 Q4 dump 探索两种尚未覆盖的 A 构向聚合方式，并加诊断对照解释「负 decision 共性偏移」是否为通用扰动：

1. **A 聚合替代**（同一批 192 条序列的 Q4 dump，仅改变 token 选择/聚合；每层 engine 9/14/19/24/29 分别算方向；四 cell 逐层单位方向平均融合）：
   - `last1`：提取段最后一个内容 token 的残差；
   - `tailslice32`：提取段最后 32 个内容 token 均值；
   - `alltokens`：提取段全部非特殊 token 均值（不做 content/stopword 过滤）；
   - `topnorm10`：提取段按 engine L19 残差范数 top-10 内容 token 均值；
   - `prompt_last_decision`：real_decision × off 的最后一个 prompt token 残差（target−control 方向）。
2. **C 固定**：上述 A 统一在 `multi5_c0.5`（layers 9/14/19/24/29 每层 c=0.5）下测试（v1 中该 C 配置 best |Δ| 最高 0.7778、均值 0.4448）。
3. **诊断对照**（不改判据，仅解释）：
   - `control_random`：固定随机种子生成的单位方向（每层独立归一化随机向量）— 在 `L19_c0.3` 与 `multi5_c0.5` 各 1 条件，用于量化“任意扰动”造成的通用 decision 漂移；
   - `reverse_fusion_{word}`：ABCD v1 的 `fusion_all` 方向取负（5 层均在），在 `multi5_c0.5` 下 3 条件，用于判断方向符号是否有可逆的语义效应。

## 二、条件与样本量

- 词：`angry` / `jealous` / `happy`。
- 条件 20 个：
  - 3 词 × 4 聚合模式（last1 / tailslice32 / alltokens / topnorm10）在 `multi5_c0.5` 下 = 12；
  - 3 词 × `prompt_last_decision` 在 `multi5_c0.5` 下 = 3；
  - 诊断 5：`control_random_L19_c0.3`、`control_random_multi5_c0.5`、`reverse_fusion_{angry,jealous,happy}_multi5_c0.5`。
- 每条件 30 条原 prompt × R_inj=1；共 600 注入 + 600 裁判 = **1,200 GEN**（单引擎约 70 min）；baseline 复用 pilot3 90；协议同 `ba-3axis-v1`（greedy、max_new=64、同引擎归零盲评、严格解析重试 1、Q2-A 阈值不变、硬约束同前）。
- 方向表：`data/generated/emotion171/option4/steer_vectors_loadable_abcd2.json`（slots 100–118，`status=draft_diag_abcd2`、`test_only=true`），不动既有表/106/注册。
- 辅助 B 任务：Stage 2 结束后对 top 4 条件（按 best |Δ|）跑 `abcd_aux.py`（forced-choice 12 + open 12，chat 模板；judge 用 chat 模板 `enable_thinking=False` + max_new=96 修正 v1 aux 的解析失败；auxiliary_only 不参与 pass）。

## 三、判据与解释

- 主判据不变：任一非诊断条件 Q2-A `condition_passed=true` 且硬约束全过 → `pass=true`（诊断条件即使命中也不得作为情绪方向成功，只作对照说明）。
- 若仍全部未达：报告 20 条件分布、聚合方式对比、随机对照与反向对照的读数，并据此解释负 decision 偏移是通用扰动还是方向特异；不做阈值调整、不 promote、不扩全量。
- 若出现 hit：同样不自动 promote；另行预注册确认 + 人工审查后再谈。
- 多重比较声明：20 条件探索性；best 需看幅度与同向（≥20/30）及可复现性。

## 四、产物

- 方向/表：`abcd2_directions_stats.json`、`abcd2_vectors.npz`、`steer_vectors_loadable_abcd2.json`；条件 `abcd_conditions_v2.json`。
- 主验收：`etests/abcd_v2{,_raw}.json`、`abcd_v2.md`、`abcd_v2.log`。
- 辅助：`etests/abcd_v2_aux.{json,md,log}`。
- 脚本：`build/motivation_v2/emotion171/option4/build_abcd2_directions.py`、`abcd_behavior.py`（读 conditions 的 table）、`abcd_aux.py`。
- **不修改**：`public/`、catalog/registration/calibration、既有 106 方向与 v1 表；不 promote、不扩全量。
