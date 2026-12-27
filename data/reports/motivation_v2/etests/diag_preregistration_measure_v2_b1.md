# 预注册方案：B1 批——增益调制实验（g≠1，注入路径 C 类）

- 预注册时间：2026-12-26 12:30（文件 ctime 12:30:09；13:28 修订运行方式与子集文件名细节 mtime 13:28:39；均早于 B1 批 14:13 采集。A 批采集中，A 结果不改变本预注册参数）。
- 人类授权：2026-12-26 答复「AB」——B = 授权 C 类注入路径实验（prefill / 多头（多方向） / **增益调制**），同样按新基线带随机≥3 种子与反向对照。
- 依据：`RULING-20261226-BASELINE-CONTROLS`；引擎 `compose_step`（`vendor/strata/engine/include/cx_steer/scalar_step.hpp`）：`Δp = alpha_abs + (g−1)(p_dev−p_bar)`，`alpha_abs = c·h_norm`，`p_tgt = clamp(p_bar+Δp, clamp_lo, clamp_hi)`；g 由 STEER unit 的 `g` 字段直接传入，**无需改引擎**。
- 动机：A 批测试「测量口径（max_new 256 + chat 裁判）」；B1 测试「注入路径：状态相关增益」。calib 显示 `sigma/h_norm≈0.11–0.15`，候选 `c=0.2` 时 `alpha_abs=0.2·h_norm` 为常数位移；g 调制状态偏差项 `p_dev−p_bar`（典型量级 ~σ≈0.13·h_norm）。

## 一、条件清单（10 条件）

- 候选：`angry_fusion_all_multi5_c0.2`（slot 230，layers 9/14/19/24/29，c=0.2；A 批有效最高候选 / v1 有效最高）。
- g 取值：**g=0.0**（Δp = alpha_abs，去除状态偏差项）与 **g=2.0**（Δp = alpha_abs + (p_dev − p_bar)，放大状态偏差项）。g=1.0 为 A 批同候选/同随机/同反向条件（同批参照，不重复采集）。
- 每 g 5 条件：
  1. `angry_fusion_all_multi5_c0.2_g{g}`（emotion_candidate）
  2. `reverse_angry_fusion_all_multi5_c0.2_g{g}`（reverse_control，slot 240 = −slot 230）
  3. `random_s2026122601_multi5_c0.2_g{g}`、`...2602...`、`...2603...`（random_control，slots 150/151/152；种子 2026122601/02/03，与 A 批同一随机种子清单预注册）
- 方向表：复用 `data/generated/emotion171/option4/steer_vectors_loadable_measure_v2.json`（sha f912da677ba8d8b1，不新建不改表）；unit 公式与 A 批相同，唯一差异是 `g`（及 `g_raw` 同值）。
- baseline：复用 A 批新 baseline（`measure_v2_a_s0of2_raw.json` 的 30 条，max_new=256 贪婪确定性、同协议同裁判）；不重跑。
- 采集参数与 A 批完全一致：生成 `max_new=256`、`temperature=0`、`seed=0`、`R_inj=1`；裁判 chat 模板 `enable_thinking=False` × `P3.JUDGE_TEMPLATE`（rubric `ba-3axis-v1` 未改）、`judge_max_new=128`、`judge_shuffle_seed=20261220`、归零盲评、严格解析重试 1 次。
- 规模：10 条件 × 30 prompt = 300 注入 GEN + 300 裁判 GEN；预计划分 2 分片（shard0=gpu1：g=0.0 的 5 条件；shard1=gpu0：g=2.0 的 5 条件）。

## 二、分析口径（预先写定）

- 主判据：Q2-A（`|mean_delta|≥1.0` ∧ 同向 `≥20/30` ∧ 缺失≤5% ∧ 至少 1 轴）不变；`pass` 只认 `emotion_candidate` 条件；随机/反向对照即使命中仅诊断，不计成功、不得 promote。
- 随机零分布：按 g 分组（每 g 3 随机种子：max \|Δ\|、mean \|Δ\|、signed、最佳轴方向）；词特异效应须幅度与方向同时超过同 g 随机 max。
- 反向对照：每 g 的 reverse vs candidate 最佳轴符号与幅度（是否翻号）。
- 跨 g 对比（描述性）：g=0.0 / 1.0（A 批）/ 2.0 的候选与随机分布并列；不改判据。
- 硬约束：同 A 批（identity_ok 全 true、inject_failures=0、audit_missing=0、zero units=0、judge 无 steer_audit、baseline 无 steer_audit、parse failure <5%）；并核对 audit 中的 clamp 命中计数（增益调制预期改变 clamp/状态相关项）。
- 质量诊断：n_tokens / 截断率 / 句末标点率 / 配对 SEM 同 A 批。

## 三、分支与处置

1. 任一 g 候选命中 Q2-A 且硬约束全过且超过同 g 随机 max：仅候选信号 → 不 promote、不扩 106；另行预注册确认批。
2. 均未命中：如实登记，不改阈值；B2（同层多方向）另行预注册。
3. 硬约束未过或无效条件 ≥2：如实登记并按原因处置（先修后测）。

## 四、产物与边界

- 条件：`etests/measure_v2_b1_conditions.json`（10 条件全集）与两份子集 `measure_v2_b1_g0.0_conditions.json` / `measure_v2_b1_g2.0_conditions.json`（各 5 条，`build_measure_v2_b1_conditions.py`）。
- 运行（顺序单引擎，gpu1，`--no-baseline`，复用 A baseline）：先 `--conditions ..._g0.0_conditions.json --tag measure_v2_b1_g0 --max-new 256 --judge-max-new 128 --judge-mode chat --judge-template pilot3 --judge-repeat 0`，完成后 `--conditions ..._g2.0_conditions.json --tag measure_v2_b1_g2`（同参数）。条件/参数不变，仅拆分两段顺序执行。
- 分析（合并两段，baseline 取 A 批 shard0）：`analyze_measure_v2.py --tag measure_v2_b1 --raw measure_v2_b1_g0_raw.json --extra-raw measure_v2_b1_g2_raw.json --baseline-raw measure_v2_a_raw_s0of2.json`。
- 边界：不改 `public/`、catalog/registration/calibration、既有表/106；不 promote；106 保持 `draft` / `injectable_directions=0`；T5/T7/T9 仍 blocked；不扩 106；不改 Q2-A 阈值/rubric；引擎 `--mtp 0` 固定。
- 元数据更正备注（采集后 15:59 统一时间戳表述时重写，ctime 12:30:09 为初建）：§四 分析命令中 A baseline 文件名为拟名 `measure_v2_a_s0of2_raw.json`，实际为 `measure_v2_a_raw_s0of2.json`；raw 内 `prereg` 字段为 runner 默认值（指向 A 批预注册），B1 实际预注册为本文件；"先于采集"证据 = ctime 12:30:09 + raw `started_at`=14:13:47。
