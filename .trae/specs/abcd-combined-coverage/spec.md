# Spec：ABCD 联合覆盖实验（2×2 前置 + ABCD v1/v2/v3 + B 辅助任务）

- 状态：**已完成（2026-12-26）**；0 条件达 Q2-A；106 保持 draft、T5/T7/T9 blocked、未改阈值、未 promote、未扩全量。
- 人类依据：2026-12-20「下次 ABCD 一起改，火力覆盖（保证速度与成功率）」；2026-12-26 确认「先跑完 2×2 再启动 ABCD 联合覆盖；B 保留 Q2-A 主判据、新增行为任务/辅助指标」。
- 总报告：`data/reports/motivation_v2/etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md`
- 变更记录：`.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`
- 预注册：`etests/diag_preregistration_{cot_source_2x2,abcd_v1,abcd_v2,abcd_v3}.md`

## 一、目标与约束

- 目标：在 3 词（angry/jealous/happy）上同时改动 A 构向口径、B 测量与验收口径（Q2-A 主判据不变 + 新增辅助行为任务）、C 注入递送/机制（单层/多层/晚层/剂量）、D 工程口径（Q4 同精度、chat 模板辅助、`--mtp 0`、vLLM MTP 核查），以火力覆盖方式搜索达到 Q2-A（|mean_delta|≥1.0 ∧ 同向≥20/30）的配置。
- 约束：不改 Q2-A 阈值/rubric；不 promote；不扩 106 词；不改 `public/`、catalog/registration/calibration；不重试已穷尽旧 T5 杠杆（改为新构向/新注入组合探索）。

## 二、Requirements

- REQ-1 2×2 前置：Q4 probe dump 192/192 → q4/bf16 向量 → 12 方向 Q4↔BF16 余弦 gate（均值≥0.95、最小≥0.90）→ 表 → 12 条件行为验收。
- REQ-2 ABCD v1：Q4 同精度逐层方向（layers 9/14/19/24/29/34/36/39）；A=每词 2×2 best cell 或 fusion_all；C={L19_c0.3, multi5_c0.2, multi5_c0.3, multi5_c0.5, multi5_late_c0.2}；30 条件。
- REQ-3 ABCD v2：替代 A token 聚合（last1/tailslice32/alltokens/topnorm10 融合 + prompt_last_decision）+ 诊断（随机方向 L19_c0.3/multi5_c0.5、反向 fusion_all×3）；20 条件。
- REQ-4 ABCD v3：跨词中心化方向（centered_fusion_all/dec）@multi5_c0.5 与 L19_c0.3；9 条件。
- REQ-5 B 辅助：forced-choice 12 与 open 12（auxiliary_only，不改主判据）；对 v1/v2 top4 与 chat30（原 30 prompt chat 模板版）运行。
- REQ-6 诚实与边界：硬约束逐项报告；未达项/无效项如实标注；不 promote/不扩全量；证据链落盘。
- REQ-7（v4 增补，回应 GN-004 W-2）：5 随机种子 × {L19_c0.3, multi5_c0.5} 诊断对照估计通用扰动零分布，仅诊断不作为成功。

## 三、验收标准

- AC-1：2×2 gate 通过并落盘（实际 mean 0.99893 / min 0.99774）；12 条件行为完成（pass=false 0/12，best happy_rp_off decision −0.6333/7-of-30；hard 全过）。
- AC-2：v1 30 条件完成：pass=false 0/30；hard 全过（parse 28/900=3.11%）；best −0.7778（9/30）；25/30 负 decision。
- AC-3：v2 20 条件完成：pass=false 0/20；hard parse 30/600=5.0% → 未全过（如实登记）；best 为 random control −0.6552；反向不翻号。
- AC-4：v3 9 条件完成：pass=false 0/9；hard 全过（parse 4.81%）；best −0.5385。
- AC-5：B 辅助完成：aux v1/v2 forced delta 全 0；open 弱信号；chat30 全 q2a_like=false、max |Δ|≤0.5；random 仍与情绪相当。
- AC-6：锚点/报告/manifest/验收矩阵更新；`check_public_contracts` PASS；无遗留后台进程；未改阈值/promote/扩全量。
- AC-7（v4）：10 条件完成、hard 全过（parse 4/300=1.33%）、0/10、9/10 负向、max |Δ| 0.4333；用于零假设复现。
- AC-8（人类裁决增补，2026-12-26，`RULING-20261226-BASELINE-CONTROLS`）：随机/反向零假设对照纳入后续强制基线已写入锚点与协议增补（同层/同配置/同 c ≥3 随机种子 + 反向对照同批运行、报告随机零分布、词特异效应须超出随机零分布、随机/反向对照不计成功不得 promote、Q2-A 阈值与 rubric 不变）；同时完成响应级详细原因核查（64-token 截断 100%、baseline 评分天花板、稀疏大负跳/SEM≈0.29、对照 vs 情绪：非配对 mean abs 0.269 vs 0.347 / 配对 0.284 vs 0.343），写入总报告 §六/§七 与 `behavior_acceptance_protocol_proposal.md` §4；复现脚本 `build/motivation_v2/emotion171/option4/audit_response_level.py` → `etests/abcd_response_level_audit_20261226.json`。

## 四、结果与三段交接

### (1) 工程过程

2×2 前置（dump→q4→bf16→gate→table→12 条件行为）→ v1（30 条件，900+900 GEN，5225.7 s，0/30）→ v2（20 条件，600+600 GEN，3293.3 s，0/20 + 随机/反向诊断）→ v3（9 条件，270+270 GEN，1471.7 s，0/9）→ B 辅助（aux v1 502.8 s、aux v2 501.2 s、chat30 1407.5 s）→ 汇总报告与锚点。

### (2) 交接状态

- **已闭合**：2×2（0/12）、ABCD v1（0/30）、ABCD v2（0/20，hard 未全过）、ABCD v3（0/9）、aux v1/v2/chat30；全部完成；0 命中 Q2-A。
- 未闭合/边界：无 Q2-A 命中；v2 parse 5.0% 使 hard 未全过（探索性）；B 辅助 n=12/30 弱；106 仍 draft、T5/T7/T9 blocked；下一步方向待人类 13:00 裁决。

### (3) 最终结果

- 今日总：81 条件行为验收（2×2 12+v1 30+v2 20+v3 9+v4 10）+ 辅助任务；最高 |Δ| **0.7778**（v1，9/30，该条件 condition_valid=false；有效最高 v1 −0.7333/10-of-30）、最高同向 **11/30**；0 条件达到 Q2-A；81 条件中 19 个 condition_valid=false（有效 62/81）。
- 核心诊断：**随机方向对照（−0.6552）≈ 或高于最强情绪方向（−0.6429）；反向方向仍为负（−0.22~−0.37）；跨词中心化不增大（max −0.5385）；chat30 随机（+0.4/+0.3667）与情绪相当** → v4 多随机种子复现：任意注入扰动的通用负向偏移可复现（9/10 负向，mean abs 0.24、max 0.433）；v2 单随机 −0.655 为高抽样；情绪有效最高 0.733 略高于随机 max 0.433，仍远未达 Q2-A；词特异强效应未证明，不作机制定论。
- 证据：`ABCD联合覆盖_v1_v2_v3_报告_20261226.md`、`abcd_v1/v2/v3.{json,md,raw}`、`abcd_v1_analysis.*`、`abcd_v1_aux/abcd_v2_aux/abcd_v1_chat30_aux.*`、`abcd_conditions_v{1,2,3}.json`、方向表 `steer_vectors_loadable_abcd{,2,3,_chat30}.json`、方向统计 `abcd{,2,3}_directions_stats.json`。

## 五、人类裁决增补（2026-12-26，RULING-20261226-BASELINE-CONTROLS）

- 裁决：随机/反向零假设对照纳入后续强制基线（≥3 随机种子同批运行 + 反向 −v 对照；报告随机零分布；词特异效应须超出随机零分布；随机/反向对照不计成功、不得 promote；Q2-A 阈值/rubric 不变；缺失对照的报告视为不完整）。
- 同时完成响应级原因核查并写入总报告 §七：64-token 截断 100%、baseline 评分天花板（8.50/8.83/7.20）、稀疏大负跳（SEM≈0.29）、对照 15 条 vs 情绪 54 条 decision（非配对 mean abs 0.269 vs 0.347；配对 0.284 vs 0.343）；可能原因按 C1–C5 排序并标注证据强度与未定性；复现脚本 `build/motivation_v2/emotion171/option4/audit_response_level.py` → `etests/abcd_response_level_audit_20261226.json`。
- 落盘：总报告 §六/§七、`behavior_acceptance_protocol_proposal.md` §4、`current-note.md`、`.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`、`ASK-20261220-02_final_report.md` 第十四节、`acceptance_emotion171_20261219.{md,json}`；GN-004 审查 `06d0dd49-5268-421d-b077-a52b5253e820` 警示放行（W-1..W-7 已修，见 checklist §K）。

## 六、Subagent 台账

| 阶段标签 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| GN-004-spec 审查 | — | GN-004 | 独立审查结论（警示放行 W-1..W-4） | a754f12a-102b-478a-8e7c-83bfb4e2ae75 | `.trae/specs/abcd-combined-coverage/checklist.md` | 回退 spec 三件套修订 | 已完成（警示放行，无阻断/无 SOFT_BLOCK；W-1..W-4 已修/登记） |
| T1 | — | 主线程（非subagent） | 2×2 前置 + 行为 0/12 | 主线程（非subagent） | `data/reports/motivation_v2/etests/cot_source_2x2_*` | 保留 raw 重跑 | 已完成 |
| T2 | — | 主线程（非subagent） | ABCD v1 30 条件 0/30 | 主线程（非subagent） | `data/reports/motivation_v2/etests/abcd_v1.*` | 保留 raw 重跑 | 已完成 |
| T3 | — | 主线程（非subagent） | B 辅助 v1 + chat30 | 主线程（非subagent） | `etests/abcd_v1_aux.*`、`abcd_v1_chat30_aux.*` | 保留 raw 重跑 | 已完成 |
| T4 | — | 主线程（非subagent） | ABCD v2 20 条件 0/20 | 主线程（非subagent） | `etests/abcd_v2.*` | 保留 raw 重跑 | 已完成 |
| T5 | — | 主线程（非subagent） | B 辅助 v2 | 主线程（非subagent） | `etests/abcd_v2_aux.*` | 保留 raw 重跑 | 已完成 |
| T6 | — | 主线程（非subagent） | ABCD v3 9 条件 0/9 | 主线程（非subagent） | `etests/abcd_v3.*` | 保留 raw 重跑 | 已完成 |
| T7 | — | 主线程（非subagent） | 汇总报告 + 锚点 + 契约 PASS | 主线程（非subagent） | `etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md`、`current-note.md` | 回退锚点修订 | 已完成 |
| T8 | — | 主线程（非subagent） | v4 随机零假设复现 10 条件 | 主线程（非subagent） | `etests/abcd_v4.*`、`abcd_conditions_v4.json`、`abcd4_random_stats.json` | 保留 raw 重跑 | 已完成 |
