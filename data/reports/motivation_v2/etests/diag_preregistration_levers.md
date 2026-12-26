# 预注册方案：换杠杆 3 词小规模诊断（换层 + 多方向组合）

- 预注册时间：2026-12-20（在数据采集前写定）
- 人类依据：2026-12-20 决策项 3——「若继续追单轮强效应，需要换杠杆（换层/多头融合/推理期调制/换评审口径），并按预注册方案先做 3 词小规模诊断，不直接上全量。」
- 背景（已确认事实）：pilot3 c=0.3 best |mean_delta|=0.3448/5-of-30；E1 饱和 c=0.5 best 0.40/7-of-30（且 c=0.1 与 0.2 输出逐 token 一致）；方案4 三词对比/多层 best 0.5185/9-of-30 与 0.5172/10-of-30；全量 106 词中心化对比方向初筛 best 0.7241/9-of-30、0/106 通过；top30 边界 c=0.5 全部 0 通过。106 方向保持 `draft`，未改阈值、未 promote。
- 目标：在不动 Q2-A 判据、不扩到全量的前提下，用 3 词小规模诊断检验两类新杠杆是否能把行为效应推到阈值：**H1 换层（单层位置）** 与 **H2 多方向组合（同层多头融合/叠加）**。

## 冻结的条件与样本量

- 词：`jealous`（slot 71）、`afraid`（slot 85）、`nostalgic`（slot 45）（与 pilot3 相同，便于直接对比）。
- Prompt：复用 `data/reports/motivation_v2/behavior_prompts_v1.json` 30 条（Q1-B 内部意图脑；同一套）。
- Baseline：复用 pilot3 baseline（30 prompt ×3 replica =90 GEN，既有盲评分数；noise_floor=0.0）。
- 裁判：同引擎归零盲评 `ba-3axis-v1`，同 rubric/JUDGE_TEMPLATE/解析严格解析；R_inj=1。
- 总样本：H1 450 注入 +450 裁判 =900 GEN；H2 180 注入 +180 裁判 =360 GEN；合计 **1,260 GEN**（约 50 min）。
- 层映射（已由 T4e 验证）：HF hidden_states[10/15/20/25/30] → engine layer 9/14/19/24/29。

### H1 换层（单层扫描，using token-level paired directions）

- 方向：`data/generated/emotion171/option4/candidates.json` 的 `token_L{10,15,20,25,30}_paired` 对应层（由既有 token_level 480 篇内容 token 均值差计算；方向文件即 `steer_vectors_loadable_token_paired_multilayer.json` 中各层的单位向量）。
- 条件：`layer_9`、`layer_14`、`layer_19`、`layer_24`、`layer_29`；每条件 3 词×30 prompt×R_inj=1；统一 c=0.3。
- 单位：每次 GEN 单个 unit（layer=对应层，dir_slot=正槽位，按 `t7_inject.build_unit` 同公式用自己的层 `calib.json` 的 p_bar/h_norm/sigma/layer_group 构造；clamp_lo/hi=p_bar±3σ）。
- 问题：是否存在某一单层的位置显著优于 layer19（best |mean_delta| 或同向率）。

### H2 多方向组合（同层多头融合/叠加，T5 layer19 方向）

- 方向选择规则（数据驱动、预注册）：对每个目标词，在 `directions.npz` 106 个词中按归一化方向余弦取 **正相关 Top-2 其他词**（避免混入反义/相反方向）：
  - jealous → envious (cos 0.717, slot 72) + aggrieved (cos 0.587, slot 57)
  - afraid → fearful (cos 0.979, slot 86) + panicked (cos 0.926, slot 87)
  - nostalgic → longing (cos 0.877, slot 46) + sentimental (cos 0.762, slot 48)
- 向量：H2 的三个方向统一取 T5 `steer_vectors.json` 的 engine layer19 单位行（目标词与邻居同源；不改既有产物，仅生成本诊断专用方向表 `diag_mix.json`）。
- 条件（每个词 2 种剂量，共 6 条件）：
  - `mix_sum0.3`：3 个 unit（target + 2 邻居），每个 c=0.1（三 unit 的 alpha 之和≈单 c=0.3 的名义幅度）；`alpha_abs_i=0.1*h_norm19`。
  - `mix_each0.3`：3 个 unit，每个 c=0.3（名义总幅度=3×单 c=0.3；每个 unit 单独按 clamp 规则处理，预期大部分单元不触顶；若引擎 audit/identity 失败或输出异常，如实记录并按失败处理，不调阈值）。
- 问题：多方向同层叠加是否能把最佳 |mean_delta|/同向率推高到阈值。

## 主终点与判据（不移动阈值）

- 对每个条件（词×条件）逐轴计算（与 pilot3 完全同口径 `compute_condition_stats`）：
  - `mean_delta`（per-prompt: injected − baseline，R_inj=1 vs R_base=3）
  - `same_sign` = 与 mean_delta 同号的 prompt 数（分母 30，缺失 prompt 如实计 missing）
  - `abs_mean_delta`、`condition_passed`（Q2-A：|Δ|≥1.0 ∧ 同向≥20/30 ∧ >noise_floor+0.5 ∧ noise_floor≤0.5 ∧ 缺失≤5% ∧ 至少 1 轴命中）。
- 硬约束：注入 `identity_ok` 全 True、`inject_failures` 总 0、裁判阶段无 steer_audit、归零 `STEER_OK units=0`、judge 解析失败率 <5%。
- **成功判据**：任一条件达到 Q2-A `condition_passed=true` 且硬约束全过（=协议内单轮强效应信号）；不以任何事后阈值解释替代。
- **不成功处置**：若全部条件 <1.0 或同向 <20/30，则如实报告「换层/多头组合在 3 词上不足以达阈值」，不扩全量；后续若要继续，另立预注册方案（如推理期调制或换独立评审口径）再评估。
- **成功后的前置条件**：即使 P1 有命中，也不直接 promote/上全量；需在未见过的相邻词或新 prompt 上做预注册确认实验、并按 T5 人工审查通过后才讨论 promote。
- 额外记录（诊断性、不改变主判据）：audit clamp_hit_pos/neg/sat、输出长度/空输出/重复率（简单质量检查）、按轴的分布。

## 产物与可复现

- 方向表：`data/generated/emotion171/option4/steer_vectors_loadable_token_paired_multilayer.json`（H1，已存在）与新建 `.../steer_vectors_loadable_diag_mix.json`（H2）。
- 脚本：`build/motivation_v2/emotion171/option4/lever_diag_p1.py`
- 输出：`data/reports/motivation_v2/etests/lever_diag_p1_raw.json`、`lever_diag_p1.json`、`lever_diag_p1.md`、`lever_diag_p1.log`。
- 不修改：`public/`、catalog/registration/calibration、Q2-A 阈值；不 promote；不启动全量。

## 执行中止记录（2026-12-20 22:00）

- 人类 2026-12-20 裁决补充（归因修正与下一步）：换层/多头组合属已穷尽杠杆，停止重试；唯一批准改为 3 词规模 2×2 构向口径诊断（见 `diag_preregistration_cot_source_2x2.md`）。
- P1 在 **4/21 条件完成（120/1260 GEN：jealous_L9 / afraid_L9 / nostalgic_L9 / jealous_L14，每个 30/30）** 时人工中止；`lever_diag_p1_raw.json` 标记 `status=aborted_superseded_by_human_ruling_20261220`，未进入裁判阶段、未生成 `lever_diag_p1.json/.md` 统计报告，**不用于任何统计或结论**。
