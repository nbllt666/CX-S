# Checklist：ABCD 联合覆盖实验

- 顶部状态：**13/13 勾选行已闭合（AC-1..AC-8 顶层 8 项：AC-1a/1b、AC-2、AC-5a/5b/5c、AC-3、AC-4、AC-6a/6b、AC-7、AC-8a/8b）**；结果为 0 命中 Q2-A；不宣称达标、不 promote、不扩全量。
- 对应 spec：`spec.md`；tasks：`tasks.md`。

## A. 2×2 前置

- [x] AC-1a Q4 probe dump 192/192、27 GB、692.9 s；Q4↔BF16 方向余弦 gate mean 0.99893 / min 0.99774 passed。证据：`etests/cot_source_2x2_prereq.{json,md}`。
- [x] AC-1b 2×2 行为 0/12：best happy_rp_off decision −0.6333（7/30）；hard 全过（identity 360/360、parse 4/360=1.11%）；elapsed 1739.7 s。证据：`etests/cot_source_2x2_behavior.{json,md,raw}`。

## B. ABCD v1

- [x] AC-2 30 条件完成（900+900 GEN，5225.7 s）：pass=false 0/30；hard 全过（parse 28/900=3.11%）；best `jealous_best_decision_thinking_multi5_c0.5` decision −0.7778（9/30）；median |Δ|=0.3897；25/30 负 decision；A fusion_all 0.4117 vs best 0.3932；C multi5_c0.2 0.4520/0.7333、c0.5 0.4448/0.7778、c0.3 0.4264/0.5、L19_c0.3 0.4095/0.6333、late 0.2796/0.4483。证据：`abcd_v1.{json,md,raw}`、`abcd_v1_analysis.*`。

## C. B 辅助任务

- [x] AC-5a aux v1（top4，502.8 s）：forced-choice delta 全 0.0（C 4/12）；open decision +0.5/+0.25/+0.1667/−0.1667（n=12，same-sign 3/12 等）。
- [x] AC-5b aux v2（top4 含 random，501.2 s）：forced delta 全 0；open decision +0.5/+0.333/+0.333 vs random +0.083；action +0.5/+0.333/+0.333/0.0；warmth −1.917/−0.833/+0.25/−0.75。
- [x] AC-5c chat30（原 30 prompt chat 模板版，1407.5 s）：baseline parse 30/30；全 `q2a_like=false`；jealous_fusion_all_multi5_c0.5 decision +0.3667（14/30）、warmth +0.5；control_random decision +0.4（6/30）、action +0.3667；幅度均 ≤0.5（warmth=0.5 达边界）。

## D. ABCD v2 / v3 与诊断

- [x] AC-3 v2 20 条件完成（600+600 GEN，3293.3 s）：pass=false 0/20；**hard parse 30/600=5.0% 未满足 <5%（`parse_failure_rate_lt_0.05=false`，探索性）**；best 为诊断 `control_random_L19_c0.3` decision −0.6552（9/30）；最强正式条件 `angry_tailslice32_multi5_c0.5` −0.6429（8/30）；random_multi5 −0.4643；reverse 三词均负（−0.2222~−0.3704）不翻号。证据：`abcd_v2.{json,md,raw}`。
- [x] AC-4 v3 9 条件完成（270+270 GEN，1471.7 s）：pass=false 0/9；hard 全过（parse 13/270=4.81%）；best happy_centered_fusion_dec_multi5_c0.5 decision −0.5385（5/30）；中心化后未增大。证据：`abcd_v3.{json,md,raw}`。

## E. 收尾

- [x] AC-6a 总报告与锚点更新：`etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md`、`current-note.md`、`.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`、`ASK-20261220-02_final_report.md`、`acceptance_emotion171_20261219.{md,json}`、expand tasks/checklist、`artifacts_manifest.json`。
- [x] AC-6b 未改 Q2-A 阈值/rubric；未 promote；106 保持 `draft`、T5/T7/T9 仍 blocked；未扩 106 全量；`check_public_contracts` PASS（27 文件）；无遗留后台进程。

## F. 未闭合项 / 诚实边界

1. 今日 0 条件达到 Q2-A；最高 |Δ|=0.7778、同向最高 11/30；不宣称情绪 steering 成功。
2. v2 因 parse 5.0% 未过硬约束，仅探索性。
3. aux 任务 forced-choice 有 ceiling（C=4/12）、n=12/30，仅辅助；不参与 pass。
4. 核心诊断：随机/反向/中心化/chat 模板对照一致提示通用扰动+测量噪声占主导（**诊断性假说，非定论**）；下一步方向待人类裁决（2026-12-26 已裁决：随机/反向对照纳入强制基线，见 §J）。

## G. GN-004 独立审查与 W 项修正（2026-12-26）

- 审查 agent：`a754f12a-102b-478a-8e7c-83bfb4e2ae75`；结论：**警示放行**（无阻断、无 SOFT_BLOCK）。
- W-1（已修）：披露 condition_valid 无效条件：2×2 1/12（jealous_decision_off 缺 2/30）、v1 6/30（含最高分条件缺 3/30=10%）、v2 8/20、v3 3/9（含最高分条件缺 4/30=13.3%）；合计 81 条件中 19 无效、有效 62/81；各阶段有效最高：2×2 happy_rp_off −0.6333（7/30，valid）、v1 angry_fusion_all_multi5_c0.2 −0.7333（10/30）、v2 control_random_L19_c0.3 −0.6552（9/30，诊断）、v3 jealous_centered_fusion_all_multi5_c0.5 −0.5000（8/30）。
- W-2（已修）：随机/反向结论降级为**诊断性假说（待复现，非定论）**（随机仅 2 条件/单种子、v2 parse 5.0% 仅探索性、最高分含无效条件）。
- W-3（已修）：变更文档 parse 统一为 28/900=3.11%；CHAT30 实为 v1 top4 + random = 5 条件；幅度表述改为 ≤0.5（warmth=0.5 达边界）；check_public_contracts 已复跑 PASS（27 文件）；变更文档 §四 陈旧“运行中”已更新为完成。
- W-4（已修）：台账已按 T1–T7 展开并回填 GN-004 actual agent id。

## H. v4 随机零假设复现（GN-004 W-2 后增补）

- [x] AC-7：10 条件（5 种子×L19_c0.3/multi5_c0.5）完成（300+300 GEN，1571.8 s）；pass=false 0/10；hard 全过（parse 4/300=1.33%，1/10 条件无效）；best `random_s2026122604_L19_c0.3` decision −0.4333（8/30）；9/10 负向；mean abs 0.24–0.25、max 0.4333。证据：`abcd_v4.{json,md,raw}`、`abcd_conditions_v4.json`、`abcd4_random_stats.json`。
- [x] GN-004 W-2 复现结论更新：随机通用负向偏移可复现但幅度 ~0.2–0.43（v2 单随机 −0.655 属高抽样）；情绪有效最高 0.633–0.733 略高于随机 max 0.433；词特异强效应未证明；总条件 81、无效 19、有效 62。

## I. GN-004 复审记录（v4 与 W-1..W-4 修正核验）

- 复审 agent：`a754f12a-102b-478a-8e7c-83bfb4e2ae75`；结论：**警示放行**（无阻断、无 SOFT_BLOCK；W-5..W-7 为文档同步项，已修：81 条件/19 无效/62 有效统一、11/11 验收、结论降为诊断性、≤0.5 边界、T1→T8 依赖链与 frontmatter 更新）。
- 最终验收状态：13/13 勾选行已闭合（AC-1..AC-8）；0 条件达 Q2-A；未改阈值、未 promote、未扩 106、public PASS（27 文件）、无遗留后台进程。

## J. 人类裁决增补与详细原因核查（2026-12-26，AC-8）

- [x] AC-8a 人类裁决「纳入」已登记为 `RULING-20261226-BASELINE-CONTROLS`：随机方向对照（同层/同配置/同 c ≥3 独立种子，与候选同批运行）+ 反向方向对照（−v）纳入后续任何行为验证批次强制基线；报告随机零分布；词特异效应须超出随机零分布（幅度与方向）；随机/反向对照即使命中 Q2-A 仅诊断、不计成功、不得 promote；Q2-A 阈值/rubric 不变；缺失对照的报告视为不完整；预注册须预先写明随机种子。落盘：总报告 §六、`behavior_acceptance_protocol_proposal.md` §4、`current-note.md`、变更文档、`ASK-20261220-02_final_report.md` 第十四节、`acceptance_emotion171_20261219.{md,json}`。
- [x] AC-8b 响应级详细原因核查（仅既有 raw 复算，未新增实验；复现 `build/motivation_v2/emotion171/option4/audit_response_level.py` → `etests/abcd_response_level_audit_20261226.json`）：输出 100% 触及 `max_new=64` 截断（baseline 仅 6.7% 以句末标点结束；69 条件分布 0–5/30，多数 1–2/30）；baseline 均值 decision 8.50/action 8.83/warmth 7.20（0–10 量表，action SD 1.02）；典型 best 条件 neg 8–10/30、pos 2–4/30、配对 Δ SD 1.4–1.7 → SEM≈0.29（范围 0.14–0.38），与 81 条件多重比较噪声极值 ~0.8 同量级；v1–v4 69 条件中对照 15 条 vs 情绪 54 条：非配对 mean abs 0.269 vs 0.347（signed −0.264 / −0.344）、配对 0.284 vs 0.343（−0.280 / −0.336），差 ~0.06–0.08；19/81 无效均为条件内 judge 解析缺失 ≥2/30。写入总报告 §七（C1–C5 可能原因与已排除项）。

## K. GN-004 独立审查记录（2026-12-26，裁决纳入与详细原因汇报）

- 审查 agent：`06d0dd49-5268-421d-b077-a52b5253e820`；结论：**警示放行**（无阻断、无 SOFT_BLOCK；独立复算 81/19/62、各阶段最高 |Δ|、v4 9/10 负向、100% 截断、8.500/8.833/7.200 等一致；确认阈值/rubric 未动、public PASS 27、106 draft、未 promote）。
- W-1（已修）：对照 vs 情绪数字标注为**非配对总均值差**（0.269 vs 0.347）并并列**逐 prompt 配对**（0.284 vs 0.343，差 ~0.06–0.08）；跨锚点同步（总报告 §7.2、final report §十四、note、doc、acceptance md/json、spec/checklist）。
- W-2（已修）：句末标点分布改为 69 条件 0–5/30（0:11、1:26、2:21、3:8、4:2、5:1；多数 1–2/30）。
- W-3（已修）：v4 最佳轴负向细分改为 6 decision + 3 warmth（9 负向）+ 1 action 正向。
- W-4（已修）：2×2 parse 统一为 4/360=1.11%（total 报告、变更文档、final report；原 4/364 已改）。
- W-5（已修）：2085 条口径写明为「baseline + v1–v4 已评分（不含 2×2）」。
- W-6（已修）：checklist 计数统一为「13/13 勾选行（AC-1..AC-8 顶层 8 项）」。
- W-7（已修）：新增只读复现脚本 `audit_response_level.py` 与产物 `abcd_response_level_audit_20261226.json`，登记 `artifacts_manifest.json`（100 条）。
- 观察项 O-1（已修为括注 chat30 辅助 14/30 不属主验收）、O-2（种子粒度写明同层/同配置/同 c）、O-3（协议提案顶部加 §4 指针）、O-4（tasks.md 补三段交接）、O-5（§2.6 通用扰动混杂加「诊断性」）、O-6（spec 章节序号已理顺：§五 增补 → §六 台账）。
