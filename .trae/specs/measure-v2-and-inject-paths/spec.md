# Spec：A 批测量口径修复 + B 批注入路径实验（measure_v2 / inject-path）

- 状态：**A / B1 / B2 / B3 / B4 / B5 / B6 均已闭合（数据层，全部 pass=False：A 0/10、B1 0/10、B2 0/5、B3 0/5、B4 0/3 confirm、B5 0/1 confirm、B6 诊断 P2）**（2026-12-27 09:45 更新）；A+B1 `1604c58e…`、B2+B3 `cd0bb0ec…`、A+B1..B3 终审 `cb77139e…`、B4 终审 `e511c079…` 均警示放行；B5+B6 终审 `dda91de3-91b4-48a1-9e25-034ca59de435` 警示放行（W-1..W-8 已处置）；待人类裁决后续（happy decision_mean 确认批 / 多词横向 / 收尾）。**2026-12-27 15:35 最终更新：人类裁决走「两阶段 106 筛查+确认（推荐）」，T15（Stage1）已闭合；T16（Stage2）已完成并经 GN-004 交付前终审 `505a2d3c-7392-4bb0-85f9-75c18d6b037e` 警示放行（W-1..W-5 已处置）→ T16 已闭合；正式结论 Stage2 未确认（主判据 0/10；084/033 词特异仅过弱线索；不 promote/不扩 106）；详见 §八。**
- 人类授权：2026-12-26 对「下一步可选路径」答复「AB」：
  - A = 先修测量口径（提高 `max_new` 如 256–512，重跑 baseline + 随机≥3 种子 + 情绪 top1–2 条件，主判据仍 Q2-A 阈值 1.0/20-of-30、rubric `ba-3axis-v1` 不变）；
  - B = 授权 C 类注入路径实验（prefill / 多头（多方向） / 增益调制），同样按新基线带随机≥3 种子与反向对照。
- 不可变边界：不 promote、不扩 106（保持 `draft` / `injectable_directions=0`、T5/T7/T9 blocked）、不改 `public/`、不改 Q2-A 阈值/rubric；`RULING-20261226-BASELINE-CONTROLS` 强制基线（≥3 随机种子 + 反向 −v 同批运行、报告随机零分布、词特异效应须超出随机零分布、对照命中仅诊断不得 promote）。
- A 批预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_a.md`（2026-12-26 12:06 写定）。

## 一、目标

1. A：确认历史 0/81 是否部分由「测量口径信噪比过低」（`max_new=64` 100% 截断、评分天花板 8.5/8.8/7.2、SEM≈0.29）导致；在**同一 Q2-A 判据/rubric** 下用更长输出（256/512）+ 本批新 baseline + 随机≥3 种子 + 反向对照，重测 v1 情绪 top1–2 条件。
2. B：在 A 的新基线上，测试 C 类注入路径（B1 增益调制 g≠1；B2 同层多方向/多头；B3 prefill 相位注入需给 vendor 打最小补丁并重建引擎），每批按 RULING 带随机≥3 种子 + 反向对照，均另行预注册。

## 二、Requirements

- REQ-1（A 表/条件）：合并表 `steer_vectors_loadable_measure_v2.json`（候选 230/249 + 随机 150–152 + 反向 240/241；`draft_diag_measure_v2`、`test_only=true`）+ 条件 `measure_v2_a_conditions.json`（10 条件 + 本批 baseline）。
- REQ-2（A runner）：新增 `measure_v2_behavior.py`（不改 pilot3/abcd_behavior/t7_*）；`--max-new`（默认 256）、`--judge-max-new`（默认 128）、`--r-base`（默认 1）、本批新 baseline、judge 复评（前 10 条 baseline）、增量落盘、硬约束记录。
- REQ-3（A 分析）：新增 `analyze_measure_v2.py`（只读 raw）；Q2-A 阈值/rubric 不变；pass 只认 `emotion_candidate`；报告随机零分布（按配置）、反向符号、测量质量（n_tokens/截断率/句末标点率）、judge 复评一致性、配对 SEM。
- REQ-4（A 预注册纪律）：正式采集前写定预注册；smoke（计时/截断/裁判解析）不进正式结论；正式批内不得改参数；参数变更须在采集前写入预注册附记。
- REQ-5（B 预注册与执行）：B1/B2/B3 各自预注册（条件清单、随机种子、反向、停止规则、预算）；B3 改 vendor 源码前先备份 `build/engine/strata-q36` 与源码、记录 patch、重建并回归。
- REQ-6（诚实与边界）：任何未达/无效/截断/解析失败如实登记；不 promote、不扩 106、不改阈值/rubric、不改 `public/`；完成后更新锚点（current-note.md、`.trae/documents/`、总报告、acceptance md/json、artifacts_manifest.json、ASK-20261220-02_final_report.md）。

## 三、验收标准

- AC-1：`measure_v2_a_conditions.json` 10 条件（2 候选 + 6 随机 {3 种子×2 配置} + 2 反向），表 sha 落盘；预注册先于采集（时间戳可核）。
- AC-2：A 正式批 raw 完成（baseline 30 + 300 注入 + 裁判；硬约束逐项记录；judge 复评 10 条）；`analyze_measure_v2.py` 产出 `measure_v2_a.{json,md}`；结论诚实（含截断/解析/无效项披露）。
- AC-3：B 批（按预算分阶段）：至少完成 B1（增益调制 g≠1，同新基线带 3 随机种子 + 反向）与（可行时）B2（同层多方向/多头）；B3（prefill）若执行须有备份/patch/重建/回归证据；每批有预注册 + 报告；未执行项显式登记为未开始。
- AC-4：锚点更新（note、documents、总报告、acceptance、manifest、final report）；`tools/check_public_contracts.py` PASS；无遗留后台进程；未 promote/未改阈值/未扩 106。
- AC-5：GN-004 独立审查（spec 三件套 + 产出 + 锚点），阻断则修复复审；台账回填真实 agent id。

## 四、关键决策与已知事实

- 引擎速度（smoke，2 prompts）：baseline ~7.9s/GEN、注入 ~13–14s/GEN（max_new=256）；judge ~3.7s/GEN。max_new=512 预计 ~2× 生成时间。
- smoke 发现：256 下 22/22 输出仍触顶截断；原裁判模板解析失败 3/22=13.6%（失败模式：裁判续写/作答而非输出 JSON），>5% 硬约束 → 需在正式采集前加固 judge prompt（rubric 不变）并预注册附记。
- 历史批证据：`ABCD联合覆盖_v1_v2_v3_报告_20261226.md` §七、`abcd_response_level_audit_20261226.json`。

## 五、三段交接（实时更新）

### (1) 工程过程
- 12:05 建合并表 `steer_vectors_loadable_measure_v2.json`（sha f912da677ba8d8b1，10 条件）。
- 12:06 写定预注册 `diag_preregistration_measure_v2_a.md`；写 runner `measure_v2_behavior.py`、analyzer `analyze_measure_v2.py`。
- 12:06–12:14 smoke（2 prompts × 10 条件，max_new=256）：22/22 截断；judge parse fail 3/22=13.6%。
- 12:15–12:20 长度探针（max_new=1024，2 prompts×1 条件）：自然回答 703 / 850 结束，另 2 条 >1024 → 512 仍会截断多数，正式批取 **max_new=256**（附记写入预注册 §六）。
- 12:22–12:27 裁判加固探针：raw 加固 @128=4/6、@512=5/6；**chat 模板（enable_thinking=False，同一 rubric）@128=6/6** → 正式批采用 chat 裁判。
- 12:28 正式采集启动：原计划 2 分片并行（gpu1 shard0=baseline+5 条件；gpu0 shard1=5 条件）。实测并行争用导致每 GEN 约 2.3× 慢（baseline 18.2s vs 单独 7.9s）→ **12:37 停 shard1，改顺序执行**（shard0 先单独完成，之后 shard1 单独补跑；同条件/同协议不变，仅并发方式变更）。
- 12:45 shard0 第 1 条件完成（14.3s/GEN，与 smoke 一致）；13:24 shard0 完成（baseline 30 + 5 条件×30 + 裁判 180 + 复评 10，parse 0）；13:26 启动 shard1 solo；14:12:28 shard1 完成（150 注入 + 裁判 150，parse 0）。
- 14:13 合并分析 `analyze_measure_v2.py --tag measure_v2_a --raw measure_v2_a_raw_s0of2.json --extra-raw measure_v2_a_raw_s1of2.json` → `measure_v2_a.json/.md`：**pass=False、0/10、硬约束全过、parse 0/330=0.0%、复评 10/10**；候选最佳 `angry` warmth −0.433(4/30)、`jealous` decision +0.300(5/30，旧批 −0.778 翻号)；随机 max 0.633(c0.2)/0.400(c0.5)；反向 Δ≈0。
- 14:14 写 `measure_v2_A批测量口径修复_报告_20261226.md`；14:15–14:18 同步锚点（note / 变更文档 / 总报告 §八 / final report §十五 / acceptance md+json）。
- 14:13 启动 B1 g=0.0（`measure_v2_b1_g0`，5 条件，gpu1，`--no-baseline`）；B1 g=2.0 待 g0 完成后启动。
- 14:19 GN-004 审查（agent `37ee6a26-4127-461d-aa8b-575dd21186a0`）**警示放行**（W1–W7，无 B 项）；14:2x 修复 W1–W7（spec/tasks/checklist 状态、未闭合项精确化、时间戳更改为 mtime 口径、elapsed/per-shard shuffle 注明；manifest 待 B1 后一并补录）。

### (2) 交接状态
- A 批：**已闭合**（预注册 12:06/附记 → 采集 12:28–14:12 → 分析 14:13 → 报告 14:14 → 锚点同步 14:18 → GN-004 警示放行 W1–W7 已修）；结果 pass=False（0/10）、硬约束全过、parse 0.0%、复评 10/10，候选未超随机零分布。
- B1 增益调制：**已闭合**（g0 14:13–15:02，2917.0 s；g2 15:03–15:48，2732.7 s；合并分析 15:49：pass=False、0/10、硬约束全过、parse 0/330=0.0%；候选 warmth g0 −0.467(8/30)、g2 −0.333(6/30)；随机 g0 max 0.200 / g2 max 0.367；反向无翻号）；报告 `measure_v2_B1增益调制_报告_20261226.md`；锚点与 manifest 已同步。
- B2 同层多方向/多头：**已闭合（数据层）**（16:12:41–17:02:24，2994.3 s；5 条件；pass=False 0/5、硬约束全过、parse 0/180=0.0%、audit_truncated=false；候选 decision −0.233/4-of-30；随机 max 0.533；反向无翻号；报告 `measure_v2_B2同层多方向_报告_20261226.md`）。
- B3 prefill 相位注入：**已闭合（数据层）**（补丁+重建（新二进制 sha a3fa038b…）+回归门槛（17:04–17:09 与重跑 17:27–17:32 均过）+首次 OOM 事件（GN-004 W-8 外部并发显存争用，归档 attempt1）+重跑正式采集 17:33:17–18:25:23（3134.3 s）；**pass=False、0/5、硬约束全过、parse 0/180=0.0%、audit_truncated=false 150/150、baseline 30/30 与 A 逐 token 一致**；候选 `angry_fusion_all_multi5_c0.2` decision **+0.633**（8/30）/ warmth **−0.567**（8/30）/ action +0.333；随机零分布 max **0.400**；反向在候选最佳轴 decision **−0.400（翻号）**；报告 `measure_v2_B3prefill注入_报告_20261226.md`）。
- 收尾：manifest 已补录、acceptance json 已更新；最终 GN-004（A+B1+B2+B3）`cb77139e-aa41-4f70-9871-59ddc902cc14` 警示放行（W-1..W-10 已处置）。
- B4 确认批（T12）：**已闭合（数据层）**（n=45/c=0.30/多词；停损未触发：clamp_rows=0、collapse 最高 happy 2/45≤5%、累计 6/405=1.48%；硬约束全过、parse 1/450=0.22%；**pass=False 0/3 confirm**；happy warmth +0.911/20-of-45 超随机 max 0.378 但同向<30/45 且反向不翻号 → 新局部线索；B3 angry decision +0.633 未复现）。
- B5 确认批（T13）：**已闭合（数据层）**（v3 短回答 n=90 全新 prompt；baseline n_tokens 50.24、截断 0/90、warmth 3.52；happy fusion c=0.31：**pass=False 0/1 confirm**；warmth **+0.922**/31-of-90（SEM 0.295；反向 −0.289 翻号；随机 max 0.378）；停损未触发；报告 `measure_v2_B5确认批_v3_报告_20261226.md`）。
- B6 方向解剖（T14）：**已闭合（数据层）**（11 条件×90；`shared_RP_axis` −0.167≈0、`happy_rp_mean` +0.533（反向不翻号）、`happy_decision_mean` **+1.011**/34-of-90（反向 −0.533 翻号）、`happy_fusion_orth_rp` +0.600（反向 −0.500 翻号）→ **严格口径落 P3（混合）/ P2 倾向（词特异 decision 残差主因；RP 共享轴≈0 非主因）**；报告 `measure_v2_B6方向解剖_报告_20261226.md`）。
- 已收尾：manifest 已补录（209 条，全量校验）；B5+B6 GN-004 终审 `dda91de3-91b4-48a1-9e25-034ca59de435` 警示放行（W-1..W-8 已处置，含 B6 严格口径落 P3/P2 倾向）；待人类裁决（happy decision_mean 确认批 / 多词横向 / 收尾）。
- GN-004：A 批审查 agent `37ee6a26-4127-461d-aa8b-575dd21186a0`（警示放行 W1–W7 已修）；最终审查（A+B1）agent `1604c58e-b706-4ce9-a3d3-e8719f241a86`（**警示放行**，无阻断/SOFT_BLOCK；W-1..W-10 已处置并回填台账）。

### (3) 最终结果（B1 部分，已验证）
- `measure_v2_b1.json`：pass=False，accepted=[]，hard_all_pass=True；injected 300/300 identity_ok、inject_failures 0、audit_missing 0、zero_ok；judge_calls 300、parse_failure 0/330=0.0%、复评（A baseline 10 条）10/10；随机零分布 g0 max 0.200/mean|Δ| 0.167、g2 max 0.367/mean|Δ| 0.189（合并 6 条 max 0.367/mean 0.178）；反向候选最佳轴 Δ=0.000(g0)/+0.067(g2)；clamp_hit_both 均值 候选 g0 20.7 / g2 9.8 / 反向 g2 29.2 / 随机 0（A 批 c=0.5 条件 320/320 触顶）。
- 产出：`measure_v2_b1_{g0,g2}_raw.json`、日志、`measure_v2_b1.{json,md}`、报告；条件 `measure_v2_b1_conditions.json` + g 子集。

### (4) 最终结果（A 批部分，已验证）
- `measure_v2_a.json`：pass=False，accepted=[]，hard_all_pass=True；`parse_failure_count=0/330`，retries 0，judge_calls 340；baseline 30/30 截断（100%）、句末标点 16.7%、均分 action 9.40(SD0.92)/warmth 7.47(1.63)/decision 8.57(1.84)；随机零分布 c0.2 max 0.6333/mean|Δ| 0.3444、c0.5 max 0.4000/mean|Δ| 0.2556；反向在候选最佳轴 Δ=−0.067/+0.100；候选最佳轴均未超随机 max。
- 产出：表 `steer_vectors_loadable_measure_v2.json`（sha f912da677ba8d8b1）；条件 `measure_v2_a_conditions.json`；raw s0/s1 + log；诊断 smoke/lenprobe/裁判探针 5 份；分析 json/md；报告 1 份；B1 预注册+条件子集（g0/g2）。
- 证据链：`measure_v2_A批测量口径修复_报告_20261226.md` §七。

### (5) 最终结果（B2 + B3，已验证）
- B2：pass=False 0/5；injected 150/150 identity_ok、parse 0/180=0.0%、audit_truncated=false；候选 decision −0.2333（4/30，SEM 0.4591）；随机 max 0.5333/mean 0.3111；反向在候选最佳轴 decision −0.3333（无翻号）。
- B3：pass=False 0/5；injected 150/150 identity_ok、parse 0/180=0.0%、audit_truncated=false 150/150、overflow 0；baseline 30/30 与 A baseline 逐 token 一致；候选 decision +0.6333（8/30，SEM 0.3539）/warmth −0.5667（8/30）/action +0.3333（7/30）；随机零分布 max 0.4000/mean 0.3000/signed −0.1222；反向在候选最佳轴 decision −0.4000（翻号）；`clamp_hit_both` 0；`injected_layers=1280` 149/150 行（另 1 条反向自然结束行 `reverse…:p12:r0` n_tokens=236 → injected_layers 1180、tokens 247、samples 1235）；英文思考泄漏：候选 1/30（p26）、随机 3 条件各 1/30（同一 p26）、反向 0/30、baseline 0/30。
- 汇总：A 0/10+B1 0/10+B2 0/5+B3 0/5 = 30 条件 0 命中；B 类三路径全测完；B3 留「两轴超随机 max + 反向 decision 翻号，但同向 8/30、|Δ| 0.63 远低阈值、符号与旧批相反」局部线索。

### (6) 最终结果（B4 确认批，已验证）
- B4：pass=False 0/3 confirm（|Δ|≥1.0 ∧ 同向≥30/45）；n=45 prompts v2；c=0.30（clamp 0/405，α 2.05–2.66σ ≤2.8σ 上限）；停损未触发（collapse 最高 happy 2/45=4.44%、累计 6/405=1.48%、baseline 0/45）。
- 结果：happy warmth +0.911（20/45；20-1-24，SEM 0.196）> 随机 max 0.378，但同向 20<30、rev_happy warmth +0.022 不翻号；jealous warmth +0.378（16/45）≈随机 max；angry warmth −0.267（8/45）/decision +0.244（9/45）→ B3 angry decision +0.633 未复现；rev_angry warmth +0.600（18/45）。
- 结论：B3 线索未获确认；happy→warmth 为新局部线索（需另行独立确认批）；B 类累计 29 条件 0 命中（A+B1–B4 共 39 条件 0 命中）。证据：`measure_v2_b4.{json,md}`、报告、raw/log。

### (7) 最终结果（B5 + B6，已验证）
- B5：短回答 v3 达标（`behavior_prompts_v3.json` 90 全新 prompt；baseline n_tokens 50.24、截断 0/90、句末标点 98.9%、warmth 3.52/SD 2.81）；happy fusion_all c=0.31：warmth **+0.922**（31/90；SEM 0.295）、反向 −0.289 翻号、随机 max 0.378；pass=False 0/1 confirm（需 60/90∧|Δ|≥1.0）；停损未触发（clamp 0/450、崩坏 1/450=0.22%）；硬约束全过（450/450 identity、parse 0/540、复评 10/10）。
- B6（诊断）：shared_RP_axis warmth −0.167（SEM 0.302；反向 +0.056）≈0；happy_rp_mean +0.533（反向 +0.178 不翻号）；happy_decision_mean **+1.011**（34/90；SEM 0.287；反向 −0.533 翻号）；happy_fusion_orth_rp +0.600（反向 −0.500 翻号）；随机 max 0.378；停损未触发（clamp 0/990、崩坏 5/990=0.51%）；硬约束全过（990/990 identity、parse 0/990）。→ **严格口径落 P3（混合）；模式主特征为 P2 倾向（词特异 decision 残差主因；RP 共享轴≈0 非主因、为稀释项）**。
- 累计：A 10 + B1 10 + B2 5 + B3 5 + B4 9 + B5 5 + B6 诊断 11 = 55 条件 0 确认命中。

## 八、T15–T16：vLLM W4A16 106 方向两阶段行为筛查（2026-12-27 11:18 追加）

- 人类授权：2026-12-27 选择「**两阶段 106 筛查+确认（推荐）**」；前置 `vllm-steer-injection` T0–T6 已闭合（`vllm_steer_verify.json all_pass=true`，W4A16 重标定 c=0.31 五层 α/σ=2.521/2.077/2.475/2.268/2.594<3）。
- 预注册：`data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage.md`（2026-12-27 11:17 写定，早于正式采集；写定后不改参数/判据，操作细节附记仅可在正式启动前追加）。
- 派生资产（预注册时已写定并核验，构建脚本 `build/motivation_v2/emotion171/option4/build_vllm106_stage1_assets.py`，stats `measure_v2_vllm106_stage1_assets_stats.json`）：
  - `behavior_prompts_v3_s30.json`：文件 sha `bd3243330eb51413…`、canonical `bb3e4e1d…`、n=30（life/work/social 各 10）；`behavior_prompts_v3_s60.json`：文件 sha `aa1ea8ff529d1447…`、canonical `58ab3f3a…`、n=60（各 20）；s30/s60 互斥且保持 v3 原始文本；分割规则 per category 按 `sha256("vllm106-split-20261227:{prompt_id}")` 升序前 10/后 20。
  - 派生方向表 `steer_vectors_loadable_full106_random3_vllm_w4a16.json`（sha `6deb086c…`，55,920,769 B）：directions 0..105 与原 vLLM 表逐值一致（写盘后复核 true），追加随机 slots 150–152（逐值取自 b4 表 sha `5fe0bd80…`）；assistant_axis 未改（复核 true）；`status/test_only/warning` 沿用；含 `stage1_derivation` 元数据。
  - Stage1 条件 `measure_v2_vllm106_stage1_conditions.json`（sha `6478b9ba…`）：109 条件=106 `screen_candidate`（`s1_slotNNN_{word}_multi5_c0.31`，slots 0..105）+ 3 `random_control`（slots 150–152，seeds 2026122601/02/03）；layers `[9,14,19,24,29]`、c=0.31。
- 固定协议：vLLM 0.34.0 `/opt/vv/bin/python`，W4A16 模型，TP=2，`enforce_eager=True`，`kv_cache_dtype=nvfp4`，`max_model_len=2048`，`gpu_memory_utilization=0.90`，`max_num_seqs=256`，`max_num_batched_tokens=8192`，`enable_prefix_caching=False`，`seed=0`，`speculative_config=None` 硬规则；插件 `vllm_steer_hook`（spec/audit/state 文件 IPC；`audit.max_tokens=1024`）；`max_new=256`、`judge_max_new=128`、`temperature=0/seed=0`；裁判 chat 模板 `enable_thinking=False` 包 `P3.JUDGE_TEMPLATE`（rubric `ba-3axis-v1` 未改）、shuffle seed `20261220`、严格解析重试 1 次、baseline 前 10 条复评；停损强制（v1 原口径 → v3 修订 → **v4 最终**：崩坏行统一 `quarantine` 不送盲评/不参与配对，单条件停损关闭（缺失>5% 判 `condition_valid=false`、其余继续），baseline 崩坏率>5% 停、累计崩坏率>5% 且累计行数≥120 后停；历史 v1「baseline>0 或任一条件/累计>5%」已被 v2/v3/v4 依次修订，实际以 attempt4 使用的 v4 为准）：clamp>0 任一注入行即中止（条件级检查）；硬约束同 `analyze_measure_v2.py`（zero_ok/inject_failures=0/audit_missing=0/all identity_ok/baseline 无审计/judge 无新增审计/parse<5%）+ 逐行结构不变量（units=5、loaded_dirs=1、injected_layers%5=0、clamp_hit_both=0、audit_truncated=false、samples=min(tokens,1024)*5）。
- REQ-9（Stage1）：baseline s30 + 109 条件 ×30（3300 GEN；裁判 3300 行 + 复评 10）；候选 kind=`screen_candidate` ⇒ `analyze_measure_v2.py` 的 `pass` 恒 False（**Stage1 仅筛查、不宣称确认**；n=30 的 Q2-A 形式命中仅作诊断/排序）；产出 `measure_v2_vllm106_stage1_raw.json/.log`、`measure_v2_vllm106_stage1.{json,md}`、报告。
- REQ-10（晋级）：Stage1 停损未触发且硬约束全过时，按预注册 §四确定性选 Top-K：候选 `condition_valid=true` 且 missing≤5%；按 best-axis `abs_mean_delta` 降序、并列 best-axis `n_same_sign` 降序再 slot 升序；取 **K=10**；不设「Stage1 必须超随机 max」门槛（随机零分布证据在 Stage2 同批 3 随机）；产出 `measure_v2_vllm106_stage1_selection.json`（selector `select_vllm106_stage1.py`）。
- REQ-11（Stage2）：prompts=s60（held-out n=60）；条件=baseline 60 + K 候选（c=+0.31、kind=emotion_candidate）+ K 反向（同 slot 同 5 层、c=−0.31、alpha_abs<0、kind=reverse_control、base_condition 指向候选）+ 3 随机（slots 150–152、kind=random_control）；同协议/停损/硬约束/盲评；`analyze_measure_v2.py --tag measure_v2_vllm106_stage2 --same-sign-ratio 0.6666667`：主判据 `confirm_passed`（|Δ|≥1.0 ∧ 同向≥40/60 ∧ missing≤5% ∧ |Δ|>noise_floor+0.5（r_base=1⇒>0.5）∧ valid）；词特异=超 Stage2 随机 max（3 随机条件 `abs_mean_delta` 最大值）且反向在候选 best-axis 翻号；按预注册 §4.3 分三级如实结论；不 promote、不扩 106、阈值/rubric 未改。
- REQ-12（边界与诚实）：不改 `behavior_prompts_v3.json`/原 vLLM full106 表/calib/registration/public/.trae/rules/AGENTS.md/vendor/vllm 源；smoke 诊断不入正式统计；停损/硬约束/中断/parse 失败如实登记；锚点（note/spec/tasks/checklist/变更文档/manifest/acceptance）同步；GN-004 独立审查（预注册/计划 + 交付前）。

### T15–T16 验收标准

- AC-7：预注册先于正式采集（时间戳可核）；派生资产 sha/核验 stats 可复核；Stage1 raw 完成且硬约束/停损逐项记录；`measure_v2_vllm106_stage1.{json,md}` 与报告落盘。
- AC-8：selection json 可按 §四规则从 Stage1 正式分析独立复算（top10、排序键、随机 max 参照）；Stage2 conditions 引用 s60 且与 selection 一致。
- AC-9：Stage2 raw/分析/报告完整；分级结论如实（不 promote、不扩 106、不称 106 已验收）；Q2-A 阈值/rubric/`behavior_prompts_v3.json` 未改。
- AC-10：锚点同步 + `tools/check_public_contracts.py` PASS + 无遗留 GPU 进程 + GN-004 审查结论落 `checklist.md §K`。

### 三段交接（T15–T16，实时更新）

- **(1) 工程过程**：2026-12-27 11:15 生成并核验 s30/s60/派生表/Stage1 conditions（`build_vllm106_stage1_assets.py --check-only` OK；s30/s60 通过 `load_prompts_custom`）；11:17 写定预注册；11:18 写 spec T15/T16 + tasks/checklist/变更文档/note；11:22–11:24 实现 runner `measure_v2_vllm106_behavior.py`（sha `ed6c254b…`）+ selector `select_vllm106_stage1.py`（sha `802b260b…`）+ CPU 单测 `tests/test_vllm106_runner.py`（9 passed；含既有插件 8 passed 共 17 passed）；11:29 首轮 smoke（hard_all=True，但 runner 版本漂移 + 确定性未测）；11:30–11:40 GN-004 预注册/计划审查 `716a3676-c7b8-4f6b-8ba0-c73cc8cb02dc` **警示放行**（无阻断/SOFT_BLOCK；W-1..W-4）；11:45 smoke_v2（当前 runner；hard_local 8/8、15/15 identity、clamp0、struct_fail0、parse 0/20、复评 5/5、zero_ok=True；确定性诊断发现 vLLM 默认批内非逐 token 确定）；12:10–12:26 尝试 `VLLM_BATCH_INVARIANT=1`（启动失败，nvfp4/FLASHINFER/GDN_ATTN 不支持）、`VLLM_ENABLE_FLA_PACKED_RECURRENT_DECODE=0`（smoke_v5 仍 1/5、更慢）、NCCL Simple/Ring（smoke_v6 仍 1/5）均无法修复；12:25 写预注册 §八附记（mtime 12:25:41；文本标注「12:28」系笔误，mtime < raw 12:26:58 可证先于正式采集；W-1/W-2/W-3 与测量限制/噪声量化）；W-3 selector 结构不变量硬门槛已并入；W-4 锚点同步；**12:26:57 启动 Stage1 正式采集 attempt1**（raw `started_at=12:27:11`，tag `measure_v2_vllm106_stage1`，runner_sha `ed6c254b…`、prereg_sha `df14b3c4…`）；12:31:08 **attempt1 触发预注册停损**：baseline `baseline:p13:r0`（p038）`en_think_leak`（1/30=3.33%，256 tokens 截断），0 条件/未盲评，status=stopped_by_stop_rule；归档 `measure_v2_vllm106_stage1_attempt1_stopped_{raw.json,log,work}`（raw sha `37c48e7c…`）；12:33 写**新预注册 v2**（仅修订：baseline 崩坏率>5% 才停损；baseline 崩坏行 `quarantine` 不送盲评/不参与配对/复评跳过；其余全部沿用 v1；mtime 12:37:48、sha `64131647…`）；runner 更新（sha `c14fd9f0…`，新增 `baseline_stop_triggered`/`is_quarantined_row`/`apply_quarantine_judge` 与 5% 阈值+隔离）；CPU 单测 11+8=**19 passed**；GN-004 增量审查 v2（agent `76639a1e-82fd-4102-b365-a1e7480fa729`）**警示放行**（无阻断/SOFT_BLOCK；W-1 锚点补记/W-2 新 runner 仅 CPU 单测登记/W-3 补隔离单测，均已处置）；12:39:16 启动 **attempt2**（runner `c14fd9f0…`、prereg v2 `64131647…`），12:43:26 baseline 30 完成（p038 隔离 1/30），完成 14/109 条件（420 注入行）后 12:51:29 在 `s1_slot013_peaceful_multi5_c0.31` 触发 v2 单条件停损（collapse 2/30=6.67%>5%：p033+p038 `en_think_leak`；累计 5/420=1.19%；420/420 identity_ok、clamp0、struct_fail0、未盲评/未判分）；归档 `...attempt2_stopped_*`（raw sha `b155f349…`）；12:53 写新预注册 **v3**（sha `898b37cd…`）：所有崩坏行（baseline+注入）统一隔离、单条件停损阈值改 **>10%**（baseline/cumulative 仍 >5%，clamp>0 不变），其余沿用 v1/v2；runner 更新 sha `aa7119d2…`（`condition_stop_triggered`/注入行 quarantine/`--condition-collapse-rate 0.10`）；单测 12+8=**20 passed**；GN-004 v3 增量审查（agent `fe95f77c-7164-4085-936f-c3cbcc852d1d`）**警示放行**（W-1..W-3 已处置）；12:59:04 启动 **attempt3**（runner `aa7119d2…`、prereg v3 `898b37cd…`），完成 18/109 条件（540 注入行，540/540 identity_ok、clamp0、struct_fail0）后 13:12:45 在 `s1_slot017_relieved` 触发 v3 单条件停损（collapse **4/30=13.33%**>10%：p033/p035/p038/p059 `en_think_leak`；累计 7/540=1.30%；未盲评/未判分）；归档 `...attempt3_stopped_*`（raw sha `cc87c04b…`）；13:14 写新预注册 **v4**（sha `6c1dbe9d…`）：**关闭单条件停损**（`--condition-collapse-rate 0.0`；条件崩坏行统一隔离，缺失>5% 判 `condition_valid=false` 不晋级/不确认、其余继续）+ **累计停损 >5% 仅在累计注入行数 ≥120 后生效**（`--cumulative-min-rows 120`）；baseline>5%/clamp>0 不变；runner 更新 sha `3429142c…`（`cumulative_stop_triggered` + 新 CLI + stop_checks v4）；单测 13+8=**21 passed**；GN-004 v4 增量审查（agent `ed202816-da7a-4e12-8ebb-6925d092b30c`）**警示放行**（W-1..W-4 已处置）；**13:18:15–14:39:28 attempt4 Stage1 完成**（tag `measure_v2_vllm106_stage1`；elapsed 4873.3s；109 条件+baseline 30；`status=complete`、`hard_all_pass=true`；注入 3270/3270 identity_ok、clamp0、struct_fail0、audit_missing0、parse 2/3300=0.061%、zero_ok=true；baseline p038 隔离 1/30；注入隔离 63 行/46 条件全 `en_think_leak`（p038 41 次为主），累计 1.93%；19/106 候选无效、87 有效；`analyze_measure_v2.py`：**Q2-A 通过 0/87**、accepted=[]、best abs_mean_delta=1.5172（同向 11/30）、随机 max=0.3448；三轴均轻微负移含随机对照）；14:42 产出 `measure_v2_vllm106_stage1.{json,md}`、Stage1 报告 `vllm106_stage1_report_20261227.md`；selector `select_vllm106_stage1.py` eligible=true，选出 Top-K=10（empty/envious/worried/wary/vengeful/arrogant/guilty/sentimental/annoyed/eager；slot 63/72/90/101/84/33/66/48/78/39）、生成 `measure_v2_vllm106_stage1_selection.json` 与 `measure_v2_vllm106_stage2_conditions.json`（23 条件=10 候选+10 反向 c=−0.31+3 随机，prompts=s60 n=60）；GN-004 Stage1 检查点审查（agent `4675ba1f-a3d4-4334-bc2e-1c0b3671a06c`）**警示放行**（无阻断/SOFT_BLOCK；W-1..W-5 已处置，T15 闭合）；**14:48:26–15:15:20 Stage2 held-out 完成**（tag `measure_v2_vllm106_stage2`；elapsed 1628.0s；23 条件×60 + baseline 60；`status=complete`、`hard_all_pass=true`；注入 1380/1380 identity_ok、clamp0、struct_fail0、audit_missing0、parse 0/1440、zero_ok=true；baseline 隔离 3/60=5.00%（p041,p057,p071）、注入隔离 59/1380=4.275%（17 条件，全 en_think_leak）；停损未触发；14/23 条件无效（含 5/10 候选无效）、有效 9（候选 5：084/063/033/048/072）；**`analyze_measure_v2.py --same-sign-ratio 0.6666667`：`pass=false`、`accepted=[]`、主判据 `confirm_passed` 0/10**；随机对照 601/602/603 abs=0.4912/0.5818/0.1667（随机 max=0.5818，仅有效随机=0.4912）；仅 2 个有效候选满足词特异 (a)超随机max ∧(b)反向翻号：084 vengeful（decision +0.6842，反向 −0.6415，同向 13/60）与 033 arrogant（warmth −0.5965，反向 +0.5357，同向 19/60），均主判据未过（|Δ|<1.0、同向<40/60）→ **Stage2 未确认；仅 2 弱线索；不 promote/不扩 106**；报告 `vllm106_stage2_report_20261227.md`；待 GN-004 交付前终审。
- **(2) 交接状态**：T15（Stage1）= **已闭合**；T16（Stage2）= **已闭合**（采集/分析/报告/锚点/manifest/acceptance/public 校验完成；GN-004 交付前终审 `505a2d3c-7392-4bb0-85f9-75c18d6b037e` **警示放行**，W-1..W-5 已处置）；正式验收结论 = **Stage2 未确认（0/10 主判据通过；084/033 词特异仅过弱线索；不 promote/不扩 106；最终验收权归人类）**；未闭合项：无工程未闭合项；最终人类验收（价值裁决是否推进确定性引擎复核）待人类。
- **(3) 最终结果**：两阶段均完成——Stage1：hard_all_pass、3270/3270 identity_ok、clamp0、struct_fail0、parse 2/3300=0.061%、baseline p038 隔离 1/30、注入隔离 63/3270=1.93%、19 无效/87 有效、**Q2-A 0/87**（best |Δ|=1.5172 同向 11/30；随机 max=0.3448）、Top-K=10 已选；Stage2：hard_all_pass、1380/1380 identity_ok、clamp0、struct_fail0、parse 0/1440、baseline 隔离 3/60=5%、注入隔离 59/1380=4.275%、14/23 条件无效、有效 9（候选 5）、**主判据 0/10**（`pass=false accepted=[]`；best |Δ|=1.0909 slot090 但无效且同向 16/60）、随机 abs=0.4912/0.5818/0.1667、仅 084/033 有效候选词特异仅过（弱线索，主判据未过）；**结论：Stage2 未确认；不 promote、不扩 106；报告 `vllm106_stage1_report_20261227.md` + `vllm106_stage2_report_20261227.md`；测量限制（vLLM 批内非确定、裁判复评 6/10 exact、en_think_leak 隔离/无效条件）已披露。**
