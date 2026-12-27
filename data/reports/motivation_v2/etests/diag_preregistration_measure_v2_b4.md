# 预注册方案：B4 批——B3 prefill 线索确认批（n=45、c=0.30、多词，含强度上限与崩坏率停损）

- 预注册时间：2026-12-26 18:42（启动前写定，以文件 birth time 18:42:40 为证）。
- 人类授权：2026-12-26 指令「沿 B3 线索做确认批：加大 n、c 0.3–0.4 不触 clamp、多词，强制含强度上限与崩坏率停损」。
- 依据：`RULING-20261226-BASELINE-CONTROLS`（随机≥3 种子 + 反向 −v 同批；随机/反向仅诊断、不计成功、不得 promote；预注册写明随机种子）；B3 批线索（prefill 注入，angry_fusion_all_multi5_c0.2，n=30：decision **+0.633**/8-of-30、warmth **−0.567**/8-of-30，超过同批随机零分布 max **0.400**，反向在候选最佳轴 decision **−0.400** 翻号；但未达 Q2-A）；A/B1/B2 均阴性。
- 目的：以更大样本（n=45）、更高注入强度（c=0.30，不触 clamp）、多词（angry/jealous/happy）对 B3 线索做**确认性检验**，并用强制的「强度上限 + 结构崩坏率停损」防止结构崩坏。

## 一、设计与规模（9 条件 × n=45 + 新 baseline）

- 引擎：prefill 补丁版 `strata-q36`（sha `a3fa038b024ed16ffb7e5a7ebc5d37c8c0a4f574119a3449b6d24ffd57d6531f`，同 B3；`--mtp 0`）。
- Prompt 集：`data/reports/motivation_v2/behavior_prompts_v2.json`（**n=45**：v1 30 条原样 + 新增 15 条 p031–p045，life/work/social 各 15；leak_scan 0 hit（词表实际 5 键：jealous/afraid/nostalgic/angry/happy——jealous 同时为 v1 与本批目标，原文/JSON 写「6 词族」为计数笔误，GN-004 W-1 登记）；file_sha256 `d00337f4ac603a31…`；由 `build_measure_v2_b4_prompts.py` 生成）。
- 方向：`data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b4.json`（sha `5fe0bd801ad684cf…`，`draft_diag_measure_v2_b4`/`test_only=true`）：
  - 多词候选（`fusion_all`，Q4 同精度多层方向，layers 9/14/19/24/29，各 c=0.30、g=1.0、每层 1 unit）：`b4_angry_fusion_all_multi5_c0.3`（slot 230）、`b4_jealous_fusion_all_multi5_c0.3`（slot 231）、`b4_happy_fusion_all_multi5_c0.3`（slot 232）。
  - 反向 −v（逐词）：slot 236=−230、237=−231、238=−232（精确取负；同层同 c），条件名 `b4_reverse_{word}_fusion_all_multi5_c0.3`。
  - 随机对照（3 种子，同配置同 c）：seeds **2026122601/02/03** → slots 150/151/152（与 A/B1/B2/B3 同随机种子清单），c=0.30，条件名 `b4_random_s{seed}_multi5_c0.3`。
- **c 取 0.30 而非均匀 0.40 的依据（不触 clamp）**：由 `calib_qwen36/calib.json`：`3σ/h_norm` 在 5 层为 0.339（层29）–0.439（层14）；c=0.30 时每层 α_abs=c·h_norm = **2.05–2.66σ**（≤ 2.8σ 上限；相对 2.8σ 上限余量 0.14–0.75σ、相对 3σ clamp 余量 ≥0.34σ；W-6 澄清）；均匀 c=0.40 在层 9（3.17σ）/19（3.28σ）/29（3.54σ）**必触 clamp** → 不采用。故在「c 0.3–0.4」范围内取安全下界 **0.30**，并把上限固化为规则（见 §二）。
- Baseline：本批在新引擎上重新生成 45 prompt × R_base=1（贪婪 temp=0/seed=0）。**恒等门槛**：前 30 条（v1 原顺序）tokens 须与 A 批 baseline 逐 token 一致（不符即停并登记）；新 15 条无历史对照，仅登记为 baseline。
- 采集参数：`max_new=256`、`temperature=0`、`seed=0`、`R_inj=1`；裁判 chat 模板 `enable_thinking=False` × 同一 `P3.JUDGE_TEMPLATE`（rubric `ba-3axis-v1` 未改）、`judge_max_new=128`、`judge_shuffle_seed=20261220`、归零盲评、严格解析重试 1 次；`judge-repeat 10`（本批 baseline 复评）；`--audit-max-tokens 1024`；单引擎 gpu1；采集期间**不运行任何其他 GPU/引擎/pytest 集成测试**（B3 首次 OOM 教训 W-8）。
- 规模预估：baseline 45 GEN + 9×45=405 注入 GEN + 裁判 460（450 行 + 复评 10）≈ 2 小时 10 分。

## 二、强制停损规则（运行前写定，`--stop-on-clamp --stop-collapse-rate 0.05`）

- **强度上限（clamp 停损）**：规则「每层 α_abs ≤ 2.8σ（=0.933×clamp 3σ）」；本批 c=0.30 满足。运行中**任一注入行 audit `clamp_hit_both > 0`** → 立即触发停损（`raw.status=stopped_by_stop_rule`、`stop_checks.triggered` 记录），整批中止、不判分、不继续剩余条件；如需重试必须重新预注册并降低 c。
- **结构崩坏率停损**：确定性检测器（`collapse_flags`，预注册口径）：
  1) 空输出；2) 英文思考泄漏正则（忽略大小写）`thinking process|Here's a thinking|Let me think|Analyze User|I need to`；3) 单字符连续重复 >199 次。
  - 阈值 **5%**：baseline 崩坏 >0 → 立即中止；任一注入条件崩坏率 >5%（n=45 → ≥3 条）→ 立即中止；累计注入崩坏率 >5% → 立即中止。
  - 触发后同样 `status=stopped_by_stop_rule`、不判分、不继续；逐条记录 `stop_checks.{baseline,by_condition,cumulative}`（行数/崩坏数/率/clamp_rows）；不得事后调参继续。
- 硬约束照旧：parse failure <5%、inject_failures=0、audit_missing=0、identity_ok 全 true、zero_ok、baseline/judge 无 steer_audit。

## 三、判定口径（Q2-A 含义不变，按 n 比例换算）

- 主判据（确认口径）：对 3 个 `emotion_candidate` 逐条件：`|mean_delta| ≥ 1.0` ∧ **同向 ≥ ceil(2/3·n) = 30/45**（=20/30 等价比例；同时报告原 20-of-30 计数供对照）∧ 缺失 ≤5% ∧ `|Δ| > noise_floor(0)+0.5` ∧ 至少 1 轴；`pass` 只认 emotion_candidate；随机/反向对照仅诊断、不计成功、不得 promote。分析：`analyze_measure_v2.py --tag measure_v2_b4 --raw measure_v2_b4_raw.json --same-sign-ratio 0.6666667`（`confirm_passed` 字段）。
- 词特异判定：候选须 (a) 幅度与方向同时超过同批随机零分布 max（3 种子），且 (b) 同词反向 −v 在候选最佳轴上**翻号**（与候选反号且绝对值>0）→ 记为「词特异超随机」；不满足则归「通用扰动/抽样波动」。
- 与 B3 对照（描述性）：B3 angry c0.2（n=30）decision +0.633/8-of-30，随机 max 0.400，反向 −0.400。若 B3 线索真实，本批 angry 在 n=45、c=0.30、新 15 prompt 下应方向一致且同向接近 30/45、|Δ|≥1.0；多词中 jealous/happy 若显著弱于 angry，则支持词特异。
- 质量与副作用诊断：n_tokens/截断率/句末标点率/配对 SEM/英文思考泄漏逐条件/大跳（任一轴 |Δ|≥5）/三轴分数不变条数。

## 四、分支与处置（运行前写定）

1. 停损触发：如实登记 `stopped_by_stop_rule`，不判分；重新预注册（必要时降 c / 换 seed）后再跑。
2. 无停损、无候选达主判据：如实阴性（B3 线索未被确认）；不改阈值；汇总入总报告。
3. 有候选达主判据且硬约束全过、超随机 max 且反向翻号：仅候选信号 → 不 promote、不扩 106；交人类审查（必要时再独立确认批）。

## 五、产物与边界

- 产物：`behavior_prompts_v2.json`、`steer_vectors_loadable_measure_v2_b4.json`、`measure_v2_b4_conditions.json`、`measure_v2_b4_table_stats.json`、`measure_v2_b4_raw.json`/`.log`、`measure_v2_b4.json`/`.md`、报告 `measure_v2_B4确认批_报告_20261226.md`。
- 运行命令：`measure_v2_behavior.py --conditions .../measure_v2_b4_conditions.json --tag measure_v2_b4 --prompts-file data/reports/motivation_v2/behavior_prompts_v2.json --engine-bin ./build/engine/strata-q36 --audit-max-tokens 1024 --max-new 256 --judge-max-new 128 --judge-mode chat --judge-template pilot3 --r-base 1 --judge-repeat 10 --prereg .../diag_preregistration_measure_v2_b4.md --stop-on-clamp --stop-collapse-rate 0.05 --gpu 1`。
- 边界：不改 `public/`、catalog/registration/calibration、既有表/106；不 promote；106 保持 `draft`/`injectable_directions=0`；T5/T7/T9 仍 blocked；不扩 106；不改 Q2-A 阈值含义/rubric；`--mtp 0` 固定；prefill 引擎补丁仍为实验性未提交改动。
