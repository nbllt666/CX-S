# 预注册方案：B2 批——同层多方向 / 多头注入（C 类注入路径）

- 预注册时间：2026-12-26 16:12:08（文件 birth time，早于 B2 raw `started_at`=16:12:41，在 B2 批任何数据采集之前写定；**采集结束后曾两次仅对本行时间戳表述做 1 行修订**（17:05:51 改 16:13→16:12；17:27:35 补充 birth time/修订说明；均只动本行），未改动任何参数/条件/分析口径——GN-004 W-1/W-4 登记）。
- 人类授权：2026-12-26「AB」及后续裁决「B2 B3 并行，大 subagent 并发火力覆盖」——B2 = 同层多方向/多头（不改引擎），B3 = prefill 相位注入（需最小 vendor 补丁 + 重建）。
- 依据：`RULING-20261226-BASELINE-CONTROLS`（随机≥3 种子同配置同 c + 反向 −v 同批；随机/反向仅诊断、命中不计成功、不得 promote；预注册写明随机种子）；A/B1 批结论（单方向 multi5 c0.2 warmth −0.43～−0.47、同向 4–8/30；c=0.5 已 clamp 饱和）。
- 动机：现有结果均为「每层 1 个方向」。本批测「同层多方向（2 头）」：在同一 5 层同时挂两个 Q4 同精度方向（情绪融合 + 决策思考），各 c=0.2（总 alpha 0.4·h_norm ≈ 2.8σ < clamp 3σ），看多方向叠加是否产生超出单方向/随机零分布的一致位移。

## 一、条件清单（5 条件；全部 30 prompt × R_inj=1）

方向表：`data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b2.json`（sha `e2efc735022484bd…`，`status=draft_diag_measure_v2_b2`、`test_only=true`；`build_measure_v2_b2_table.py`）。
- 候选：`b2_angry_fusion_all+best_decision_thinking_multi5_c0.2`（emotion_candidate）：
  - 每层 layers 9/14/19/24/29 挂 2 个 unit：slot 230（`angry_fusion_all`，取自 abcd 表）+ slot 245（`angry_best_decision_thinking`，v1 angry 最佳 cell），各 c=0.2、g=1.0 → 共 10 unit。
- 反向 −v：`reverse_b2_angry_fusion_all+best_decision_thinking_multi5_c0.2`：slot 240=−230、slot 241=−245（逐层精确取负，`max|rev+src|=0`、cos=−1），同层同 c（每层 2 unit ×0.2=10 unit）。
- 随机对照（3 新种子，同配置同 c）：seeds **2026122621 / 2026122622 / 2026122623** → 6 个新随机方向 slot 160–165（每种子 2 方向：160/161、162/163、164/165；生成方式 `numpy.random.default_rng(seed*10+k)`、`standard_normal((5,2048))` 逐层 L2 归一化，仅在 layers 9/14/19/24/29 非零，其余层 0）；每条件每层挂 2 个随机方向各 c=0.2（10 unit）→ `random_s{seed}_multi5_2dir_c0.2`。
- baseline：复用 A 批新 baseline（`measure_v2_a_raw_s0of2.json`，30 条，同协议 max_new=256 贪婪确定性、同 chat 裁判）。

## 二、采集参数（与 A 批完全一致；仅新增审计容量与引擎路径参数）

- 生成 `max_new=256`、`temperature=0`、`seed=0`、`R_inj=1`；裁判 chat 模板 `enable_thinking=False` × 同一 `P3.JUDGE_TEMPLATE`（rubric `ba-3axis-v1` 未改）、`judge_max_new=128`、`judge_shuffle_seed=20261220`、归零盲评、严格解析重试 1 次。
- 引擎：旧引擎（未打 prefill 补丁）的副本 `./build/engine/strata-q36.noprefill_20261226.bak`（WSL 路径；与 `strata-q36` 同一二进制副本，sha 记录于运行 raw）；单引擎 gpu1，`--no-baseline --judge-repeat 0`。
- 审计容量：`--audit-max-tokens 512` —— 仅覆盖 STEER 行 `audit.max_tokens`（审计记录容量，不改注入行为），使 256-token 生成下 `audit_truncated=false`、审计覆盖全部 token；与 A/B1（审计容量 64、truncated=true）的差异仅为「审计记录更全」，不影响生效注入量（alpha/g/clamp 公式不变）。
- 表内每条件 10 unit（≤ kMaxUnits 64）；loaded_dirs 期望：候选 2（230/245）、反向 2、随机各 2。
- 规模：5 条件 × 30 prompt = 150 注入 GEN + 150 裁判 GEN。
- 运行前验证：smoke（可选，按同一 runner `--limit-prompts 2` 仅诊断）：若引擎报错/identity_ok=false/inject_failures>0/loaded_dirs≠期望，则停止并在报告中登记（不得把异常当结果）；正常则直接正式采集（正式采集开始后参数不得改）。

## 三、分析口径（预先写定）

- 主判据：Q2-A（`|mean_delta|≥1.0` ∧ 同向 `≥20/30` ∧ 缺失≤5% ∧ 至少 1 轴）不变；`pass` 只认 emotion_candidate；随机/反向对照仅诊断、不计成功、不得 promote。
- 随机零分布：按该批随机 3 种子（每种子 2 方向配置）取 best \|Δ\| max、mean\|Δ\|、signed、最佳轴方向；词特异/多方向效应须幅度与方向同时超过随机 max。
- 反向对照：反向条件在候选最佳轴上的 Δ 符号/幅度（是否翻号）。
- 跨条件描述性对比（不改判据）：A 批单方向 `angry_fusion_all_multi5_c0.2`（warmth −0.433，4/30，g=1）与 B1 `g=0.0`（warmth −0.467，8/30）、`g=2.0`（−0.333，6/30）；观察 2 方向（总 alpha 0.4）是否相对单方向（0.2）放大或饱和。
- 硬约束：identity_ok 全 true、inject_failures=0、audit_missing=0、zero units=0、baseline 无 steer_audit、judge 无 steer_audit、parse failure <5%；另核对 audit `loaded_dirs`、`units` 数、`injected_layers` 与 token 关系（期望 5 层×tokens×(2 方向 per 层 的 injected_layers 计层不翻倍)）。
- 质量诊断：n_tokens/截断率/句末标点率/配对 SEM；audit_truncated 期望 false（515 容量）。

## 四、分支与处置

1. 命中 Q2-A 且硬约束全过且超随机 max：仅候选信号 → 不 promote、不扩 106；另行预注册确认批。
2. 未命中：如实登记；不改阈值。若多方向不优于单方向，记录为 C4 路径阴性结果。
3. 运行异常（identity 失败/引擎错误）：停止，登记原因，不得把异常计入结果。

## 五、产物与边界

- 表/条件：`data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b2.json`、`etests/measure_v2_b2_conditions.json`、`etests/measure_v2_b2_table_stats.json`。
- 运行：`measure_v2_behavior.py --conditions .../measure_v2_b2_conditions.json --tag measure_v2_b2 --engine-bin ./build/engine/strata-q36.noprefill_20261226.bak --audit-max-tokens 512 --max-new 256 --judge-max-new 128 --judge-mode chat --judge-template pilot3 --r-base 1 --judge-repeat 0 --prereg .../diag_preregistration_measure_v2_b2.md --no-baseline --gpu 1`。
- 分析：`analyze_measure_v2.py --tag measure_v2_b2 --raw measure_v2_b2_raw.json --baseline-raw measure_v2_a_raw_s0of2.json`。
- 边界：不改 `public/`、catalog/registration/calibration、既有表/106；不 promote；106 保持 `draft`/`injectable_directions=0`；T5/T7/T9 仍 blocked；不扩 106；不改 Q2-A 阈值/rubric；引擎 `--mtp 0` 固定。
