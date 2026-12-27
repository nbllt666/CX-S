# vLLM W4A16 106 方向两阶段行为筛查 — 任务验收摘要（2026-12-27）

- 任务：`.trae/specs/measure-v2-and-inject-paths/` T15（Stage1）、T16（Stage2）；预注册 v4（sha `6c1dbe9d…`）及 v1–v3/attempt1–3 归档。
- 边界：不 promote、不扩 106（保持 `draft` / `injectable_directions=0`）；不改 `public/` / `.trae/rules/` / `AGENTS.md` / vendor / strata 引擎 / `/opt/vv` vllm 源 / Q2-A 阈值 rubric / 原表 / calib / `behavior_prompts_v3.json`。

## 验收判定

| 项 | 结果 | 证据 |
|---|---|---|
| 预注册先于正式采集（v1–v4；attempt1–3 停损后另写新预注册） | PASS | 4 份预注册 + attempt1–3 stopped raw/log/work 归档（sha 37c48e7c…/b155f349…/cc87c04b…）；GN-004 v1–v4 均警示放行 |
| Stage1 正式采集与硬约束 | PASS | `measure_v2_vllm106_stage1_raw.json`：complete、elapsed 4873.3s、hard_all_pass、3270/3270 identity_ok、clamp0、struct_fail0、audit_missing0、parse 2/3300、zero_ok；Q2-A **0/87**（有效候选）/0/106；Stage1 报告 `vllm106_stage1_report_20261227.md` |
| Top-K 晋级规则与 Stage2 条件 | PASS | `select_vllm106_stage1.py` eligible=true、87 有效、K=10：63 empty/72 envious/90 worried/101 wary/84 vengeful/33 arrogant/66 guilty/48 sentimental/78 annoyed/39 eager；`measure_v2_vllm106_stage2_conditions.json` 23 条件（10 候选+10 反向+3 随机）× s60 n=60 |
| Stage2 正式采集与硬约束 | PASS | `measure_v2_vllm106_stage2_raw.json`：complete、elapsed 1628.0s、hard_all_pass、1380/1380 identity_ok、clamp0、struct_fail0、audit_missing0、parse 0/1440、zero_ok；停损未触发；baseline 隔离 3/60=5%、注入隔离 59/1380=4.275% |
| Stage2 确认判定与分级 | PASS（如实阴性） | `measure_v2_vllm106_stage2.{json,md}`：`pass=false`、`accepted=[]`、主判据 **0/10**；随机 abs 0.4912/0.5818/0.1667（随机 max 0.5818；有效随机 max 0.4912）；仅 084 vengeful、033 arrogant 两个**有效**候选词特异 (a)(b) 仅过（均主判据未过：|Δ|0.68/0.60<1.0、同向 13/19<40）→ **Stage2 未确认；2 弱线索；不 promote**；报告 `vllm106_stage2_report_20261227.md` |
| 锚点/公开校验 | PASS | spec §八 / tasks / checklist §J–§K / 变更文档 / current-note 已同步；`tools/check_public_contracts.py` PASS（27 文件基线一致）；manifest/acceptance 已更新 |
| 边界与安全 | PASS | registration 仍 `draft`/`injectable_directions=0`；受保护目录未改；原表/calib/prompts v3 sha 未变；无 promote/扩 106 |

## 关键结论

- **Stage1**：`hard_all_pass=true`，但 Q2-A 通过 **0/87**（最高 |Δ|=1.5172，同向仅 11/30<20）；三轴含随机对照轻微负移；无方向特异证据。
- **Stage2**：`hard_all_pass=true`，但主判据通过 **0/10**；Stage2 baseline 恰 3/60=5% 隔离，叠加注入隔离导致 14/23 条件无效（含 5/10 候选）；仅 084/033 满足词特异点估计但仍远未达主判据，登记为弱线索；总体 **Stage2 未确认**。
- **测量限制（已披露）**：vLLM 0.34 W4A16 TP=2 批内非逐 token 确定（baseline 复跑 0/5；裁判复评 6/10 exact；噪声 SD 折算 n=30 0.51/0.48/0.59、n=60 0.36/0.34/0.42）；`en_think_leak` 隔离（Stage1 63/3270；Stage2 59/1380；baseline Stage2 3/60）；全局非特异漂移；上述限制使确认功效受限，不构成任何方向效应证据。
- **最终验收权归人类**；本批不宣称 106 全量行为验收通过；GN-004 交付前终审 `505a2d3c-7392-4bb0-85f9-75c18d6b037e` **警示放行**（无阻断/SOFT_BLOCK；W-1..W-5 已处置，见 checklist §K）。T15/T16 均已闭合，工程未闭合项为 0。

## 三段交接

- **工程过程**：attempt1–3 停损归档 → v2/v3/v4 预注册与 runner 修复 → GN-004 v1–v4 警示放行 → Stage1 attempt4（13:18:15–14:39:28，hard_all_pass，Q2-A 0/87）→ Stage1 报告/selection Top10/Stage2 条件 → GN-004 Stage1 检查点 `4675ba1f…` 警示放行 → Stage2（14:48:26–15:15:20，hard_all_pass，主判据 0/10，2 弱线索）→ Stage2 报告/本验收/manifest/public 校验 → GN-004 交付前终审（待/进行）。
- **交接状态**：T15 = **已闭合**；T16 = **已闭合**（GN-004 终审 `505a2d3c…` 警示放行，W-1..W-5 已处置）；正式验收结论 = **Stage2 未确认（0/10 主判据；2 弱线索；不 promote/不扩 106；最终验收权归人类）**；工程未闭合项 0。
- **最终结果**：证据见 `measure_v2_vllm106_stage1_raw.json`/`measure_v2_vllm106_stage2_raw.json`、分析 json/md、Stage1/Stage2 报告、selection/Stage2 条件、checklist §K、`artifacts_manifest.json`。
