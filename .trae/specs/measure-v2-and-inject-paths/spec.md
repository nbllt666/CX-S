# Spec：A 批测量口径修复 + B 批注入路径实验（measure_v2 / inject-path）

- 状态：**A 批 + B1 已闭合；B2/B3 未闭合（未开始）**（2026-12-26 更新）；A 批测量口径修复与 B1 增益调制已完成并通过 GN-004 警示放行（最终审查 agent `1604c58e-b706-4ce9-a3d3-e8719f241a86`，W-1..W-10 已处置）。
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
- B2（同层多方向/多头）、B3（prefill 注入）：**未闭合（未开始）**（需后续执行/裁决；B3 需 vendor 最小补丁 + 备份 + WSL 重建引擎 + 回归）。
- GN-004：A 批审查 agent `37ee6a26-4127-461d-aa8b-575dd21186a0`（警示放行 W1–W7 已修）；最终审查（A+B1）agent `1604c58e-b706-4ce9-a3d3-e8719f241a86`（**警示放行**，无阻断/SOFT_BLOCK；W-1..W-10 已处置并回填台账）。

### (3b) 最终结果（B1 部分，已验证）
- `measure_v2_b1.json`：pass=False，accepted=[]，hard_all_pass=True；injected 300/300 identity_ok、inject_failures 0、audit_missing 0、zero_ok；judge_calls 300、parse_failure 0/330=0.0%、复评（A baseline 10 条）10/10；随机零分布 g0 max 0.200/mean|Δ| 0.167、g2 max 0.367/mean|Δ| 0.189（合并 6 条 max 0.367/mean 0.178）；反向候选最佳轴 Δ=0.000(g0)/+0.067(g2)；clamp_hit_both 均值 候选 g0 20.7 / g2 9.8 / 反向 g2 29.2 / 随机 0（A 批 c=0.5 条件 320/320 触顶）。
- 产出：`measure_v2_b1_{g0,g2}_raw.json`、日志、`measure_v2_b1.{json,md}`、报告；条件 `measure_v2_b1_conditions.json` + g 子集。

### (3) 最终结果（A 批部分，已验证）
- `measure_v2_a.json`：pass=False，accepted=[]，hard_all_pass=True；`parse_failure_count=0/330`，retries 0，judge_calls 340；baseline 30/30 截断（100%）、句末标点 16.7%、均分 action 9.40(SD0.92)/warmth 7.47(1.63)/decision 8.57(1.84)；随机零分布 c0.2 max 0.6333/mean|Δ| 0.3444、c0.5 max 0.4000/mean|Δ| 0.2556；反向在候选最佳轴 Δ=−0.067/+0.100；候选最佳轴均未超随机 max。
- 产出：表 `steer_vectors_loadable_measure_v2.json`（sha f912da677ba8d8b1）；条件 `measure_v2_a_conditions.json`；raw s0/s1 + log；诊断 smoke/lenprobe/裁判探针 5 份；分析 json/md；报告 1 份；B1 预注册+条件子集（g0/g2）。
- 证据链：`measure_v2_A批测量口径修复_报告_20261226.md` §七。
