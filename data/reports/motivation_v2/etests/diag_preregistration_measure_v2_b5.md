# 预注册方案：B5 批——happy→warmth 线索确认 + 短回答测量设计 v3（n=90 全新 prompt、c=0.31）

- 预注册时间：2026-12-26 21:32（启动前写定，以文件 birth time 21:32:35 为证）。
- 人类授权：2026-12-26 对「后续可选」答复「1，2」——① 追 happy→warmth 线索做新确认批（n≥90 全新 prompt、c≤0.316 保持 2.8σ 上限、同配置反向+随机、继续停损）；② 先改测量设计（短回答消除 100% 截断/天花板）再复测。
- 依据：B4（n=45,c=0.30）中 happy warmth +0.911（20/45；超随机 max 0.378 但同向<30/45、反向不翻号）；B3/B4 显示 256-token 输出仍 100% 截断（自然回答 703–>1024）、action 均分 9.40 贴天花板（C1 测量口径局限未解）；`RULING-20261226-BASELINE-CONTROLS`。

## 一、测量设计 v3（短回答格式；本批唯一测量层变更）

- Prompt 集：`data/reports/motivation_v2/behavior_prompts_v3.json`（**n=90 全新 prompt**：life/work/social 各 30；与 v1/v2 文本**0 重复**；5 词族 leak_scan 0 hit；file sha `64255f6e6881f944…`）。
  - 每条 `text = base_text + SUFFIX`，统一后缀：`"\n请简短回答：先给结论，不超过 80 字，最多 3 条要点，不要展开细节。"`（模型与判官看到同一 text；所有条件一致）。
- 其余协议不变：`max_new=256`、temperature=0/seed=0、单轮；裁判 chat 模板（`enable_thinking=False`）× 同一 `P3.JUDGE_TEMPLATE`（rubric `ba-3axis-v1` 未改）、`judge_max_new=128`、shuffle seed 20261220、归零盲评、严格解析重试 1 次；`--audit-max-tokens 1024`。
- **smoke 诊断（21:27–21:31，6 prompts × 5 条件，`measure_v2_b5_smoke_raw.json`，仅诊断不进正式统计）**：
  - baseline 输出 `n_tokens` = 42–63（均值 ~52），**截断 0/6**，句末标点 6/6，空输出 0 → 截断已消除；
  - baseline 均分（n=6）：action 9.33(SD 0.94) / warmth **3.67**(SD 2.69) / decision 9.17(SD 1.21) → 短回答下 warmth 均分明显下移、方差变大（有上下空间）；action/decision 仍偏高（天花板未完全解除，正式批 n=90 报告）；
  - 速度：注入 3.1–3.7 s/GEN、baseline 2.16 s/GEN、裁判 2.32 s/GEN；c=0.31 下 `clamp_hit_both=0`、`audit_truncated=false`、identity_ok、collapse 0/30；
  - smoke 效应（n=6，噪声大，不用于结论）：happy Δ action −1.17/warmth −0.33/decision −1.33；随机 s01 warmth −2.0 等 → 正式批以 n=90 为准。

## 二、确认批设计（5 条件 × n=90 + 新 baseline）

- 引擎：prefill 补丁版 `strata-q36`（sha `a3fa038b…`，同 B3–B4；`--mtp 0`）。
- 方向表：沿用 `data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b4.json`（sha `5fe0bd801ad684cf…`；含 232/238/150–152）。
- 候选（emotion_candidate）：`b5_happy_fusion_all_multi5_c0.31`：slot 232（happy fusion_all），layers 9/14/19/24/29，**c=0.31**（α/σ：层9 2.46、14 2.12、19 2.54、24 2.27、29 2.75 ≤ **2.8σ 上限**；较 c=0.30 略强且不触 clamp；c>0.316 会超 2.8σ）。
- 反向 −v：`b5_reverse_happy_fusion_all_multi5_c0.31`（slot 238=−232，同层同 c）。
- 随机对照（3 种子同配置同 c）：seeds 2026122601/02/03 → slots 150/151/152，c=0.31，`b5_random_s{seed}_multi5_c0.31`。
- Baseline：本批用同一 v3 prompt 集（n=90）与同一引擎重新生成 90 条（R_base=1，贪婪）。
- 规模：baseline 90 GEN + 5×90=450 注入 GEN + 裁判 540 行（+复评 10）；按 smoke 实测速度估 ≈50–55 分钟；单引擎 gpu1；期间不运行任何其他 GPU/引擎测试。
- **强度上限 + 崩坏率停损（强制启用，`--stop-on-clamp --stop-collapse-rate 0.05`）**：
  - 强度上限：任一注入行 `clamp_hit_both>0` → 立即中止整批（status=stopped_by_stop_rule，不判分）；
  - 崩坏率（空输出/英文思考泄漏正则 `thinking process|Here's a thinking|Let me think|Analyze User|I need to`（忽略大小写）/单字符重复>199）：baseline 崩坏>0 或任一条件 >5%（n=90 → ≥5 条）或累计 >5% → 立即中止整批、不判分；逐条记录 `stop_checks`。

## 三、判定口径（Q2-A 含义不变，按 n 比例）

- 主判据（确认）：对 `b5_happy_...`：`|mean_delta| ≥ 1.0` ∧ **同向 ≥ ceil(2/3·90)=60/90** ∧ 缺失 ≤5% ∧ `|Δ| > noise_floor(0)+0.5` ∧ 至少 1 轴；`pass` 只认 emotion_candidate；随机/反向仅诊断、不计成功、不得 promote。分析命令：`analyze_measure_v2.py --tag measure_v2_b5 --raw measure_v2_b5_raw.json --same-sign-ratio 0.6666667`（`confirm_passed`）。
- 词特异判定：候选须 (a) 幅度与方向同时超同批随机零分布 max（3 种子），且 (b) 反向 −v 在候选最佳轴**翻号**（反号且 |Δ|>0）。
- 测量诊断（v3 相对 v1/v2）：报告 baseline/各条件 `n_tokens` 均值、截断率（期望 0）、句末标点率、空输出、三轴均分与 SD（观察 action/decision 天花板是否缓解、warmth 尺度变化）、大跳与英文思考泄漏率、配对 SEM。
- 与 B4 对照（描述性）：B4 happy warmth +0.911/20-of-45（随机 max 0.378、反向 +0.022）；本批在全新 90 prompt + 短回答 + c=0.31 下检验其是否复现并达 60/90 同向。
- 硬约束：identity_ok 全 true、inject_failures=0、audit_missing=0、zero_ok、baseline/judge 无 steer_audit、parse<5%；审计：units=5、loaded_dirs=1、audit_truncated=false、clamp=0 期望。

## 四、分支与处置

1. 停损触发 → 如实登记 stopped_by_stop_rule、不判分；重新预注册（降 c/修正）后再跑。
2. 无停损且 happy 未达主判据 → 确认失败（happy 线索不成立或仅弱线索）；如实报告，不改阈值。
3. happy 达主判据且硬约束全过、超随机 max 且反向翻号 → 仅候选信号 → 不 promote、不扩 106；交人类审查（必要时再独立确认）。
4. 若 v3 下截断仍高或崩坏率超阈：登记测量层问题，不改判据。

## 五、产物与边界

- 产物：`behavior_prompts_v3.json`、`measure_v2_b5_conditions.json`、smoke `measure_v2_b5_smoke_raw.json/.log`、`measure_v2_b5_raw.json/.log`、`measure_v2_b5.{json,md}`、报告 `measure_v2_B5确认批_v3_报告_20261226.md`。
- 运行：`measure_v2_behavior.py --conditions .../measure_v2_b5_conditions.json --tag measure_v2_b5 --prompts-file data/reports/motivation_v2/behavior_prompts_v3.json --engine-bin ./build/engine/strata-q36 --audit-max-tokens 1024 --max-new 256 --judge-max-new 128 --judge-mode chat --judge-template pilot3 --r-base 1 --judge-repeat 10 --prereg .../diag_preregistration_measure_v2_b5.md --stop-on-clamp --stop-collapse-rate 0.05 --gpu 1`。
- 边界：不改 `public/`、catalog/registration/calibration、既有表/106；不 promote；106 保持 `draft`/`injectable_directions=0`；T5/T7/T9 blocked；不扩 106；不改 Q2-A 阈值含义/rubric；`--mtp 0`；prefill 引擎补丁仍为实验性未提交改动。
