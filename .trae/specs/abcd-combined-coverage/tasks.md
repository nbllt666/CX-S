# Tasks：ABCD 联合覆盖实验

- 顶部状态：**全部完成（2026-12-26）**；0 条件达 Q2-A；106 draft、T5/T7/T9 blocked、未改阈值未 promote。
- 依赖：T1→T2→T3→T4→T5→T6→T7→T8；每 stage 完成后才下一 stage。

| Task | 内容 | 依赖 | 闭合判据/实际结果 | 状态 | 证据 |
|---|---|---|---|---|---|
| T1 | 2×2 前置：dump/q4/bf16/gate/table/12 条件行为 | — | dump 192/192（692.9 s）；gate mean 0.99893 / min 0.99774 passed；行为 0/12，best happy_rp_off decision −0.6333（7/30），hard 全过，1739.7 s | completed | `cot_source_2x2_prereq.*`、`cot_source_2x2_behavior.*`、`steer_vectors_loadable_cot_source_2x2.json` |
| T2 | ABCD v1 预注册+方向表+30 条件行为 | T1 | 预注册 v1；表 `steer_vectors_loadable_abcd.json`（sha 9c50a3aa）；30 条件 900+900 GEN，5225.7 s；pass=false 0/30；hard 全过（parse 3.11%）；best −0.7778（9/30）；median 0.3897；25/30 负 decision | completed | `diag_preregistration_abcd_v1.md`、`abcd_v1.{json,md,raw}`、`abcd_v1_analysis.*`、`abcd_conditions_v1.json` |
| T3 | v1 B 辅助（top4 + chat30） | T2 | aux v1 502.8 s（forced delta 0；open decision +0.5/+0.25/+0.1667/−0.1667）；chat30 1407.5 s（全 q2a_like false；max emotion decision +0.3667；random +0.4/action +0.3667） | completed | `abcd_v1_aux.{json,md}`、`abcd_v1_chat30_aux.{json,md}` |
| T4 | ABCD v2：替代 A 聚合 + random/reverse 诊断 | T2 | v2 预注册；表 sha 79acf605；20 条件 600+600 GEN，3293.3 s；0/20；hard parse 5.0% 未全过；best=control_random_L19_c0.3 −0.6552（9/30）> 最强情绪 −0.6429（8/30）；reverse 均负 | completed | `diag_preregistration_abcd_v2.md`、`abcd_v2.{json,md,raw}`、`abcd_conditions_v2.json`、`abcd2_directions_stats.json` |
| T5 | v2 B 辅助（top4 含 random） | T4 | aux v2 501.2 s；forced delta 全 0；open decision +0.5/+0.333/+0.333 vs random +0.083；warmth 弱/负 | completed | `abcd_v2_aux.{json,md}` |
| T6 | ABCD v3：跨词中心化方向 | T2 | v3 预注册；表 sha cd93ef4d；9 条件 270+270 GEN，1471.7 s；0/9；hard 全过（parse 4.81%）；best −0.5385（5/30）；中心化未增大效应 | completed | `diag_preregistration_abcd_v3.md`、`abcd_v3.{json,md,raw}`、`abcd_conditions_v3.json`、`abcd3_directions_stats.json` |
| T7 | 汇总报告 + 锚点回填 + 契约验证 | T3/T5/T6 | 总报告 `ABCD联合覆盖_v1_v2_v3_报告_20261226.md`；current-note/文档/ASK/acceptance/expand tasks/checklist/manifest 更新；`check_public_contracts` PASS；无遗留后台进程 | completed | 总报告、`current-note.md`、`.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`、`artifacts_manifest.json` |
| T8 | v4 随机零假设复现（5 种子×2 C） | T7（GN-004 W-2 触发） | 10 条件完成：0/10、hard 全过（parse 4/300=1.33%）、9/10 负向、max |Δ| 0.4333；v2 单随机 −0.655 为高抽样 | completed | `diag_preregistration_abcd_v4.md`、`abcd_v4.{json,md,raw}`、`abcd_conditions_v4.json`、`abcd4_random_stats.json`、`steer_vectors_loadable_abcd4.json` |
| T9 | 人类裁决「纳入」登记 + 详细情况与可能原因汇报 | T8 | `RULING-20261226-BASELINE-CONTROLS` 落盘；总报告 §六/§七（含响应级核查 C1–C5）与协议提案 §4 增补；新增复现脚本 `audit_response_level.py` → `abcd_response_level_audit_20261226.json`；GN-004 审查 `06d0dd49-5268-421d-b077-a52b5253e820` 警示放行（W-1..W-7 已修）；不改阈值/promote/扩 106 | completed | `ABCD联合覆盖_v1_v2_v3_报告_20261226.md` §六–§七、`behavior_acceptance_protocol_proposal.md` §4、`current-note.md`、`abcd_response_level_audit_20261226.json` |

## 三段交接

1. **工程过程**：T1（2×2）→ T2（v1）→ T3（aux v1+chat30）→ T4（v2）→ T5（aux v2）→ T6（v3）→ T7（总报告/锚点/GN-004）→ T8（v4 随机零假设复现）→ T9（人类裁决纳入基线 + 响应级原因核查 + GN-004 复审 `06d0dd49-5268-421d-b077-a52b5253e820` 警示放行、W-1..W-7 已修）。
2. **交接状态**：全部完成（已闭合）；0 条件达 Q2-A；106 保持 `draft`、T5/T7/T9（expand-emotion 侧）仍 blocked。
3. **最终结果**：81 条件 0 命中、19 无效、62 有效（最高 |Δ| 0.7778 invalid/有效 0.7333、同向最高 11/30）；响应级核查：100% 64-token 截断、baseline 8.50/8.83/7.20、SEM≈0.29、对照 vs 情绪非配对 0.269 vs 0.347 / 配对 0.284 vs 0.343；裁决 `RULING-20261226-BASELINE-CONTROLS` 已落盘；未改阈值/rubric、未改 public、未 promote、未扩 106。
