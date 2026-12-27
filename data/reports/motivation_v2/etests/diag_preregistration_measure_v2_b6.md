# 预注册方案：B6 批——方向解剖诊断批（RP×decision 分量拆解；v3 短回答测量；n=90）

- 预注册时间：2026-12-26 22:25（启动前写定，以文件 birth time 22:25:10 为证）。
- 人类授权：2026-12-26「有没有可能我们 steer 的是 RP 方向？」→ 讨论第 4 点「方向解剖」方案 → 「B5 结果出来了，按第 4 点的方案做方向解剖批」。
- 背景（B5 结果，`measure_v2_b5.json/.md`）：v3 短回答测量（90 条全新 prompt、`behavior_prompts_v3.json`，baseline n_tokens 50.2、截断 0/90、句末标点 98.9%）；happy `fusion_all` c=0.31：**warmth +0.922（31/90；pos31 neg9 zero50；SEM 0.295）**、action −0.233、decision −0.233；同批随机 max 0.378 / mean 0.211；反向 happy warmth **−0.289（在候选最佳轴翻号）**；**pass=False**（confirm 需 60/90 同向 ∧ |Δ|≥1.0；31<60、0.922<1.0）。
- 方向几何（abcd 表 5 层拼接）：`fusion_all`=4 格平均；对 RP 两格均值 cos 0.75–0.78（cos² 0.57–0.60）、对 decision 两格均值 cos 0.76–0.81；RP 两格跨词高度共享（跨词 cos 0.62–0.82，6 向量共享轴与各词 rp_mean cos 0.90–0.92）；decision 两格词特异（跨词 cos ≈0–0.41）；共享 RP 轴与各词 fusion_all cos 0.67–0.72。
- 目的：用「分量拆解」检验：B4/B5 观察到的 happy→warmth 弱信号（及 B3 angry 等）来自 **跨词共享的 RP/风格轴**，还是来自 **词特异 decision 轴**。

## 一、探针设计（4 探针 + 4 反向 + 3 随机 = 11 条件，n=90）

方向表：`data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b6.json`（sha `0f2aca31abea736f…`，`draft_diag_measure_v2_b6`/`test_only=true`；`build_measure_v2_b6_table.py`）。所有向量在 layers 9/14/19/24/29 逐层单位化（其余层 0），c=0.31、g=1.0（与 B5 同 dose；α≤2.75σ ≤2.8σ 上限）。
1. `b6_shared_rp_axis_multi5_c0.31`（slot 240）：逐层 `normalize(mean_{w∈{angry,jealous,happy}, c∈{rp_off,rp_thinking}} v_{w,c})`（6 个 RP 向量平均）——跨词共享 RP/风格轴。
2. `b6_happy_rp_mean_multi5_c0.31`（slot 241）：逐层 `normalize(mean(rp_off(happy), rp_thinking(happy)))`。
3. `b6_happy_decision_mean_multi5_c0.31`（slot 242）：逐层 `normalize(mean(decision_off(happy), decision_thinking(happy)))`。
4. `b6_happy_fusion_orth_rp_multi5_c0.31`（slot 243）：逐层 `normalize(fusion_all(happy) − (fusion_all·shared_RP)·shared_RP)`（对共享 RP 轴正交化后的词特异残差；残差范数 0.70–0.73，与 shared_RP 轴 cos=0）。
- 反向 −v：slot 244/245/246/247 = −240/−241/−242/−243（同层同 c）。
- 随机对照（3 种子同配置同 c，本批运行）：seeds 2026122601/02/03 → slots 150/151/152，c=0.31。
- 参照（不重跑）：B5 的 `b5_happy_fusion_all_multi5_c0.31`（warmth +0.922/31-of-90；reverse −0.289）作 fusion 参照；B5 的 3 条随机作跨批一致性参照（本批判词零分布仍以本批 3 条随机为准）。
- 测量：`behavior_prompts_v3.json`（90 条短回答 prompt，同 B5）；baseline 复用 `measure_v2_b5_raw.json` 的 90 条（同 prompt 集/同引擎 sha `a3fa038b…`/同协议；贪婪确定性）；裁判 chat 模板（同一 `P3.JUDGE_TEMPLATE`/rubric `ba-3axis-v1`）、judge_max_new=128、shuffle seed 20261220、归零盲评、严格解析重试 1 次；`--audit-max-tokens 1024`；`--no-baseline --judge-repeat 0`；单引擎 gpu1；期间不运行任何其他 GPU/引擎测试。
- 规模：11 条件 × 90 prompts = 990 注入 GEN + 990 裁判 GEN（按 B5 实测 3.0s/2.3s 估 ≈85–95 分钟）。

## 二、停损规则（强制启用 `--stop-on-clamp --stop-collapse-rate 0.05`）

- 强度上限：任一注入行 `clamp_hit_both>0` → 立即中止整批（status=stopped_by_stop_rule，不判分）。
- 结构崩坏率（空输出/英文思考泄漏正则 `thinking process|Here's a thinking|Let me think|Analyze User|I need to`（忽略大小写）/单字符重复>199）：任意条件 >5%（n=90 → ≥5 条）或累计 >5% → 立即中止整批、不判分（baseline 复用 B5：collapse 0/90、clamp 0；若需基线检查以 B5 记录为准）。
- 硬约束：identity_ok 全 true、inject_failures=0、audit_missing=0、zero_ok、judge 无 steer_audit、parse failure <5%；审计：units=5、loaded_dirs=1、audit_truncated=false、clamp=0 期望。

## 三、分析口径（诊断批；不设 pass/confirm 成功；kind=diagnostic_probe 不计入 accepted）

- 命令：`analyze_measure_v2.py --tag measure_v2_b6 --raw measure_v2_b6_raw.json --baseline-raw measure_v2_b5_raw.json`（baseline 取 B5；本批随机/反向/探针均为同批 raw）。所有条件 kind∈{diagnostic_probe, reverse_control, random_control} → accepted=[]、pass=False（设计如此，不代表失败）。
- 预注册判读规则（基于 4 探针 vs B5 fusion 参照 + 本批随机零分布 + 探针各自反向）：
  - **P1（RP/共享轴主因）**：`shared_rp_axis` 或 `happy_rp_mean` 在 warmth 上出现与 B5 同向的显著位移（\|Δ\|≥0.5 且同向 ≥20/90），而 `happy_decision_mean` 弱/不同向，且 `happy_fusion_orth_rp` 的 warmth 位移明显缩小（\|Δ\|<0.5 或同向 <20/90）→ 支持「之前主要 steer 的是共享 RP/风格轴」。
  - **P2（词特异残差主因）**：`happy_fusion_orth_rp` 仍出显著 warmth 位移（\|Δ\|≥0.5 且同向 ≥20/90），且 `shared_rp_axis`/`happy_rp_mean` 不显著 → 支持「词特异 decision 残差是主因」。
  - **P3（混合/其它）**：其余情况（如两者皆显著或皆不显著）如实报告模式。
  - 反向检验：各探针的 −v 在探针最佳轴应反号（绝对值>0）；随机零分布：本批 3 条随机 best \|Δ\| max / mean / signed。
  - 以上为诊断性判读阈值（非 Q2-A 确认门槛）；不改 Q2-A 阈值/rubric；结论只做机制解读，不得 promote/扩 106。
- 质量诊断：n_tokens/截断率/句末标点/英文思考泄漏逐条件/大跳/三轴分数不变条数/配对 SEM。

## 四、分支与处置

1. 停损触发 → `stopped_by_stop_rule`、不判分；登记并重新预注册后再跑（必要时降 c/修正）。
2. 停损未触发 → 按 §三 规则报告 P1/P2/P3 模式；如支持 P1，则后续确认批应改测 RP/风格轴的受控操纵或重新构向（如只取 decision 残差/正交化）；如支持 P2，则回到 happy 残差轴的确认设计。
3. 任何情况均不改阈值、不 promote、不扩 106。

## 五、产物与边界

- 产物：`steer_vectors_loadable_measure_v2_b6.json`、`measure_v2_b6_conditions.json`、`measure_v2_b6_table_stats.json`、`measure_v2_b6_raw.json`/`.log`、`measure_v2_b6.{json,md}`、报告 `measure_v2_B6方向解剖_报告_20261226.md`。
- 运行：`measure_v2_behavior.py --conditions .../measure_v2_b6_conditions.json --tag measure_v2_b6 --prompts-file data/reports/motivation_v2/behavior_prompts_v3.json --engine-bin ./build/engine/strata-q36 --audit-max-tokens 1024 --max-new 256 --judge-max-new 128 --judge-mode chat --judge-template pilot3 --r-base 1 --judge-repeat 0 --no-baseline --prereg .../diag_preregistration_measure_v2_b6.md --stop-on-clamp --stop-collapse-rate 0.05 --gpu 1`。
- 边界：不改 `public/`、catalog/registration/calibration、既有表/106；不 promote；106 保持 `draft`/`injectable_directions=0`；T5/T7/T9 blocked；不扩 106；不改 Q2-A 阈值/rubric；`--mtp 0`；prefill 引擎补丁仍为实验性未提交改动。
