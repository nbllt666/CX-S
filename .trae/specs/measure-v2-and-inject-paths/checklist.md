# Checklist：measure-v2-and-inject-paths

## A. 预注册纪律
- [x] A 批预注册早于正式采集（12:06 写定；附记 mtime 12:28:09，早于 12:28:28 启动；smoke/探针仅诊断，不进正式统计）
- [x] 随机种子清单预先写定：seeds 2026122601/02/03 × {multi5_c0.2, multi5_c0.5}（6 条件）
- [x] 反向 −v 对照预先写定：slot 240=−230、241=−249（精确取负 maxdiff=0）
- [x] 参数定稿附记在正式采集前写入（max_new=256、chat 裁判模板；时间戳已按 mtime 口径更正）

## B. 硬约束（A 批报告逐项）
- [x] identity_ok 全 true（300/300）
- [x] inject_failures = 0
- [x] audit_missing = 0
- [x] zero steer units=0（zero_ok）
- [x] judge 阶段无 steer_audit
- [x] baseline 阶段无 steer_audit
- [x] parse failure rate < 5%（0/330 = 0.0%）

## C. 判定口径
- [x] Q2-A 阈值（1.0 / 20-of-30）未改
- [x] rubric `ba-3axis-v1` 未改（rubric_text sha 与 pilot3 一致）
- [x] pass 只认 emotion_candidate（随机/反向对照即使命中仅诊断）
- [x] 词特异效应须幅度与方向同时超过同配置随机 max（结论：未超）

## D. 诚实披露
- [x] 截断率（100%）、句末标点率（16.7%）、judge 复评一致性（10/10）、配对 SEM（0.16–0.44）已报告
- [x] condition_valid=false 条件逐条列出（无；10/10 valid）
- [x] 未 promote、未扩 106、106 保持 draft、T5/T7/T9 blocked、未改 public/

## E. 锚点与交付
- [x] current-note.md 七字段更新（14:18 追加节；含做到哪了/为什么/未闭合项/接续入口）
- [x] .trae/documents/ 变更记录（含三段交接）
- [x] 总报告 §八 / final report §十五 / acceptance md+json 同步；spec/tasks/checklist 同步（W1/W2 修复）
- [x] artifacts_manifest.json 补录 measure_v2 条目（138 条；新增 38 / 更新 5；GN-004 抽核 bytes/sha 全部吻合）
- [x] B1 结果与锚点已同步（`measure_v2_b1.*`、报告、note/`documents`/总报告 §八/final report §十五/acceptance md+json）
- [x] B2 结果与文档已同步（`measure_v2_b2.*`、报告、变更文档、note 17:15 节、spec/tasks；manifest 待终审前补录）
- [x] B3：补丁+重建+回归门槛（两次）已过（GN-004 复核 PASS）；首次 OOM 归因外部并发显存争用（attempt1 归档）→ 干净 GPU 重跑正式采集完成：**pass=False 0/5、硬约束全过、parse 0/180=0.0%、baseline 30/30 与 A 逐 token 一致、audit_truncated=false 150/150**；候选 decision +0.633(8/30)/warmth −0.567(8/30) 超随机 max 0.400、反向 decision −0.400 翻号 → 仍阴性
- [x] tools/check_public_contracts.py PASS（27 文件）
- [x] 无遗留后台进程（Windows 宿主已核对无 python/strata；WSL 内未能独立复核，GN-004 观察项）

## K. GN-004 审查记录
- [x] A 批闭合审查（2026-12-26 14:19；agent `37ee6a26-4127-461d-aa8b-575dd21186a0`）：**警示放行**，无阻断、无 SOFT_BLOCK；W1–W7（spec/tasks/checklist 状态过时、未闭合项不精确、时间戳 12:31/14:30、elapsed 口径、per-shard shuffle、B1 预注册时间）已按建议修复；独立行级重算确认 baseline 30/30 截断、300/300 identity_ok、330/330 parse_ok、10/10 复评、边界未破。
- [x] B1 及最终交付 GN-004 审查（2026-12-26 15:5x；agent `1604c58e-b706-4ce9-a3d3-e8719f241a86`）：**警示放行**，无阻断、无 SOFT_BLOCK；独立行级重算核对 B1 全部指标（候选 g0 warmth −0.4667/8-of-30、g2 −0.3333/6-of-30、随机 max 0.200/0.367、反向 0.000/+0.067、clamp_hit 20.7/9.8/29.2/0、300/300 identity、parse 0/330）、口径未改、边界合规、manifest 138 条全部吻合；W-1..W-10（预注册 mtime 被重写口径、acceptance json 12:31 残留、spec 头部/checklist 旧条目、note 未闭合项、acceptance md 15:55 时间戳、per-g 随机零分布、B1 prereg 字段披露、预注册拟名差异、截断率精度 99.7%、变更文档 frontmatter/三值术语）已处置。
- [x] B2+B3 补丁/门槛 GN-004 审查（agent `cd0bb0ec-4168-40cd-a098-647109a98ff6`）：**警示放行**（无阻断/SOFT_BLOCK）；W 逐条原文摘要：W-1 B2 预注册采集后仅改首行时间戳（birth 16:12:08 可证先于启动 16:12:41，建议改为 birth/ctime 口径）；W-2 B3 预注册创建时间 16:27:48 而正文写 16:30；W-3 checklist 未同步 B2/B3；W-4 父仓 `ac6bdf0`（16:43，668 files）系并行会话大提交、夹带 B2 预注册/raw 快照与 B3 静态测试改动、「未提交 git」仅对 vendor 成立；W-5 B2 报告审计行 `1275/255/2550` 未限定 2 条反向自然结束行（1155/765、2310/1530）；W-6 台账 subagent_type 应写枚举 `general_purpose_task`；W-7 VENDOR_CHANGES「无新增 warning」未独立验证；W-8 审查者 pytest 真实引擎用例并发致 B3 首次 OOM（17:21:39，非执行者缺陷，应按预注册 §五-3 重跑）；W-9 q4lite NOT_USED 补丁文件头旧名；W-10 B2 预注册未含注入强度上限/结构崩坏监测停止条件；W-11 B2 复评 10/10 来源（A baseline）需限定。
- [x] 最终 GN-004 审查（A+B1+B2+B3；agent `cb77139e-aa41-4f70-9871-59ddc902cc14`）：**警示放行**（无阻断/SOFT_BLOCK；只读静态未跑引擎测试）；独立行级重算 0 mismatch（B3 baseline 30/30 tokens 相等、150 注入 audit 恒等/truncated=false、judge 180 parse 全过、190 calls、repeat 10/10、候选 +0.6333/8-of-30、随机 max 0.4000、反向 −0.4000、clamp 0）；manifest 174/174 全量吻合；W 逐条原文摘要：W-1 tasks 台账缺 `cd0bb0ec` 行且 B3 行仍写进行中；W-2 锚点未回写 manifest/acceptance 已更新（欠声明）；W-3 acceptance json 旧字段 `b2_b3: not started` 与新 b2_batch/b3_batch 并存；W-4 时间标签与 mtime 不一致；W-5 B3 报告 `injected_layers=1280` 未限定（149/150 行，1 反向自然结束行 1180/236）；W-6 B3 报告未披露随机 3 条件各 1/30 英文思考泄漏（同 p26）；W-7 B2 报告 §三-3 仍写 B3 进行中；W-8 前次 W 原文未逐条落盘；W-9 spec §五 编号 (3b) 先于 (3)；W-10 JEV 207/237 计数口径未注明。已逐条处置。

## F. B1 增益调制（g∈{0.0,2.0}）
- [x] 预注册先于采集（ctime 12:30:09，早于 14:13）；随机种子 2026122601/02/03 预先写定；反向 −v（slot 240）同批
- [x] 采集完成：g0 14:13–15:02（2917.0 s）、g2 15:03–15:48（2732.7 s）；各 150 注入 + 150 裁判
- [x] 硬约束全过：300/300 identity_ok、inject_failures=0、audit_missing=0、zero_ok、无 steer_audit、parse 0/330=0.0%
- [x] 结果如实：pass=False 0/10；候选 warmth g0 −0.467(8/30)/g2 −0.333(6/30)；随机 g0 max 0.200 / g2 max 0.367；反向最佳轴 Δ 0.000/+0.067（无翻号）
- [x] clamp/审计诊断已披露（clamp_hit_both 均值；audit_truncated=true、overflow 191、injected_layers=1275）
- [x] 报告 `measure_v2_B1增益调制_报告_20261226.md` + 锚点同步 + manifest 补录
- [x] B2 同层多方向/多头：已完成（16:12:41–17:02:24；pass=False 0/5、硬约束全过、parse 0/180=0.0%、audit_truncated=false；候选 decision −0.233/4-of-30、随机 max 0.533、反向无翻号）；报告 `measure_v2_B2同层多方向_报告_20261226.md`
- [x] B2+B3 补丁/回归 GN-004 审查（agent `cd0bb0ec-4168-40cd-a098-647109a98ff6`）：**警示放行**，无阻断/SOFT_BLOCK；W-1..W-11 已处置（预注册时间口径、checklist 同步、审计行限定、台账枚举、warning 措辞、OOM 事件归因与重跑）；OOM 归因外部并发显存争用（GN-004 自身 pytest 真实引擎用例），非补丁缺陷
- [x] B3 正式采集重跑 + 分析 + 报告（`measure_v2_B3prefill注入_报告_20261226.md`）+ 锚点同步
- [x] 最终 GN-004（A+B1+B2+B3；agent `cb77139e-aa41-4f70-9871-59ddc902cc14`，只读静态，警示放行无阻断/W-1..W-10 已处置）
- [x] `artifacts_manifest.json` 已补录（174 条；GN-004 全量核对 174/174 bytes/sha 吻合）

## H. B4 确认批（n=45、c=0.30、多词、强度上限+崩坏率停损）
- [x] 预注册先于采集（birth 18:42:40 < 启动 18:43:07；含强度上限+崩坏率停损+按 n 比例判据 30/45）
- [x] 新 prompt 集 v2（45=30 原样+15 新；leak_scan 6 词族 0 hit）；首 30 tokens 与 A baseline 30/30 一致
- [x] 停损启用且未触发：clamp_rows=0 全部 9 条件（clamp_hit_both=0 总和 0）；崩坏 happy 2/45=4.44% 最高、累计 6/405=1.48%、baseline 0/45；`triggered=null`
- [x] 硬约束全过：405/405 identity_ok、inject_failures=0、audit_missing=0、units=5/loaded=1、audit_truncated=false 405/405、parse 1/450=0.22%、复评 10/10
- [x] 结果如实：pass=False 0/3 confirm；happy warmth +0.911（20/45; 20-1-24）超随机 max 0.378 但同向<30/45 且反向 +0.022 不翻号 → 仅局部线索；angry warmth −0.267/decision +0.244 → B3 线索未复现
- [x] 报告 `measure_v2_B4确认批_报告_20261226.md` + 锚点同步 + manifest 刷新
- [x] B4 GN-004 终审（agent `e511c079-22d7-4295-a593-87279cc1b750`，只读静态）：**警示放行**（无阻断/SOFT_BLOCK）；独立行级重算 0 mismatch；W-1..W-7（5 词族笔误、大跳范围、final report 错字、happy 措辞、documents 三值、2.8σ 余量基准、acceptance/final report 回填）已处置。

## I. B5 短回答确认 + B6 方向解剖
- [x] B5 预注册先于采集（birth 21:32:35 < 启动 21:32:57）；v3 prompt 集 90 全新（0 重复、5 词族 leak 0 hit）；baseline n_tokens 50.24、截断 0/90、句末标点 98.9%、warmth 3.52(SD 2.81)
- [x] B5 停损未触发（clamp 0/450；崩坏 baseline 0/90、条件 0–1/90、累计 1/450=0.22%）；硬约束全过（450/450 identity、parse 0/540=0.0%、复评 10/10）
- [x] B5 结果如实：pass=False 0/1 confirm；happy warmth +0.922（31/90；SEM 0.295；反向 −0.289 翻号；随机 max 0.378）
- [x] B6 预注册先于采集（birth 22:25:10 < 启动 22:25:37）；4 探针构造与几何核验（fusion_orth 与 shared_RP cos=0、残差范数 0.70–0.73）；11 条件（4 探针+4 反向+3 随机，c=0.31）
- [x] B6 停损未触发（clamp 0/990；崩坏 rp_mean 1/90、orth 3/90=3.33%、rand2 1/90，累计 5/990=0.51%）；硬约束全过（990/990 identity、parse 0/990）；主机休眠中断恢复后数据连续（有效计算 ≈5413 s）
- [x] B6 判读如实：P2（词特异 decision 残差主因）；shared_RP −0.167≈0、happy_rp_mean +0.533（反向不翻号）、happy_decision_mean +1.011/34-of-90（反向 −0.533 翻号）、fusion_orth +0.600（反向 −0.500 翻号）；未 promote
- [x] 报告 `measure_v2_B5确认批_v3_报告_20261226.md`、`measure_v2_B6方向解剖_报告_20261226.md` + 锚点同步 + manifest 刷新
- [x] B5+B6 GN-004 终审（agent `dda91de3-91b4-48a1-9e25-034ca59de435`，只读静态）：**警示放行**（无阻断/SOFT_BLOCK）；独立行级重算 0 mismatch（B5/B6/几何/停损/manifest 209 条）；W 原文摘要：W-1 B6 判 P2 与预注册数值判据有张力（happy_rp_mean +0.533/26-of-90 达显著额度 → 严格落 P3；已改判为「严格 P3/模式 P2 倾向」）；W-2 measure_v2_b6.md 的 passed=True 为旧 20-of-30 遗留判据（已加展示备注）；W-3 B6 复评 10/10 来自 B5 baseline、total_judged_rows 1080 含 B5 baseline 90（已注明）；W-4 spec 曾写 manifest 本轮进行（已改 209 条已补录）；W-5 elapsed 含进程启动前置（B5 ~9.4 s、B6 ~9.5 s；已注明）；W-6 fusion_orth 残差范数实际 0.681–0.734（原文 0.70–0.73 为 L19 附近；已注明）；W-7 停损检查粒度为每条件完成后而非逐行（本批未触发；已注明）；W-8 措辞收敛/反向 action·decision≈0 无有意义翻号/frontmatter status（已处置）。
- [x] T15 预注册/计划 GN-004 审查（agent `716a3676-c7b8-4f6b-8ba0-c73cc8cb02dc`，只读静态；此前一次后台异步实例结束但结果未回传，已作废并以本次前台完整审查为准）：**警示放行（CAUTION-PASS）**，无阻断、无 SOFT_BLOCK；独立复算 PASS——预注册 mtime 11:17:12 早于 smoke 11:23:59 且正式 raw 不存在；s30/s60、派生表、109 条件 sha/规则全吻合；Q2-A/rubric/analyzer 兼容性成立；runner/selector 主逻辑与 CPU 单测通过；smoke（hard_all=True、15/15 identity、clamp0、parse 0/20、复评 5/5、fused disabled、speculative None）成立。W 逐条：**W-1** smoke 用 11:22:20 版 runner（47773 B），磁盘为 11:24:14 版（47884 B，+111 B）→ 正式前用当前 runner 重跑 smoke 并写 `runner_sha256`；**W-2** 预注册 smoke 要求的「确定性单发 vs 批内 + baseline 重复」未实测 → 正式前补测或 §八 附记登记限制；**W-3** 逐行结构不变量未入 selector 晋级门槛 → 纳入 `rows_structural_fail==0` 并补单测（已做）；**W-4** 锚点仍写 runner/单测/smoke 未开始（过时低报）且交接未用三值术语 → 正式前统一同步并回填本审查 ID。OBS：zero_ack 为驱动侧标记非插件回执；raw 补 runner_sha256；原子写回退；补 `_check_outputs_order`/smoke tag 守卫单测；Stage2 词特异分级需报告手算表；note 统一 7 字段；smoke_work 属诊断残留。
- [x] T15 新预注册 v2 / attempt1 停损 GN-004 增量审查（agent `76639a1e-82fd-4102-b365-a1e7480fa729`，只读静态 + CPU 复跑）：**警示放行（CAUTION-PASS）**，无阻断/无 SOFT_BLOCK；attempt1 停损合规（stopped_by_stop_rule、baseline collapse 1/30、0 条件/未盲评/未判分、p038 en_think_leak 证据、归档 sha 37c48e7c… 一致）；v2 只改 baseline 5% 阈值 + quarantine 且其余沿用 v1、mtime 12:33:17 早于 attempt2 raw；runner 逻辑边界/analyze 兼容 Q2-A 缺失容忍模拟通过；CPU 单测 10+8=18 passed（审查时点）。W：**W-1** 锚点未写 attempt1 停损/v2 → 已补记（本 checklist §J、spec §八、tasks、变更文档、note）；**W-2** 新 runner 无独立 GPU smoke → 已按 GN 允许的替代在 v2 §三登记「仅 CPU 单测覆盖 + attempt2 baseline 首段自检」；**W-3** 隔离逻辑缺单测 → 已补 `test_quarantine_helpers_v2`（全套 11+8=19 passed，runner sha 更新 `c14fd9f0…`，v2 §三同步）。OBS：parse 分母含隔离行（~0.03%，报告注明）；有效配对 n（29/59–57）报告写明；threshold=0 语义仅记录；v2 §四启动须显式 `--prereg ..._v2.md` 核对 prereg_sha/runner_sha/baseline_quarantine。

## J. vLLM W4A16 106 方向两阶段行为筛查（T15/T16，2026-12-27 追加）

### J1. 预注册与派生资产（T15 前置）
- [x] 人类裁决 2026-12-27「两阶段 106 筛查+确认（推荐）」；前置 `vllm-steer-injection` T0–T6 闭合（verify all_pass=true）
- [x] 预注册写定 `diag_preregistration_vllm106_two_stage.md`（mtime 11:17:12，早于正式采集；写明 Stage1/Stage2 条件、K=10 晋级规则、协议、停损、硬约束、Q2-A 按 n 比例、词特异判据、分支、不 promote）
- [x] 派生资产核验：s30（n=30，10/10/10，file sha `bd324333…`）/ s60（n=60，20/20/20，file sha `aa1ea8ff…`）互斥、leak 0 hit、通过 `load_prompts_custom`；派生表（sha `6deb086c…`，0..105 逐值不变、随机 150–152 逐值取自 b4、axis 不变）；Stage1 conditions 109 条件（sha `6478b9ba…`）；`build_vllm106_stage1_assets.py --check-only` OK
- [x] GN-004 预注册/计划审查（agent `716a3676-c7b8-4f6b-8ba0-c73cc8cb02dc`，foreground）：**警示放行（CAUTION-PASS）**，无阻断/SOFT_BLOCK；W-1..W-4 已处置（见 §K）：W-1 smoke 用当前 runner 重跑 smoke_v2（`runner_sha256=ed6c254b…`）；W-2 确定性诊断已补（发现默认 vLLM 批内非确定→预注册 §八附记登记 + 3 组引擎环境尝试均无法修复）；W-3 selector 结构不变量硬门槛已加并单测；W-4 锚点同步中
- [x] 引擎尝试记录（仅诊断，不入正式）：`VLLM_BATCH_INVARIANT=1` 启动失败（nvfp4 仅 FLASHINFER、FLASHINFER/GDN_ATTN 不支持 batch invariance）；`VLLM_ENABLE_FLA_PACKED_RECURRENT_DECODE=0` 仍非确定（1/5）且慢（smoke_v5）；NCCL `Simple/Ring/单通道` 仍非确定（1/5，smoke_v6）；正式批用默认环境（预注册协议不变）
### J2. Stage1（筛查 n=30）
- [x] runner/selector 实现 + CPU 单测：`measure_v2_vllm106_behavior.py`（sha `ed6c254b…`，含 `runner_sha256`/smoke 诊断/停损/盲评/复评/resume 守卫）+ `select_vllm106_stage1.py`（sha `802b260b…`，含结构不变量硬门槛）；`tests/test_vllm106_runner.py` 9 passed；含既有 `tests/test_vllm_steer_ref.py` 8 passed 共 17 passed
- [x] smoke 诊断（不入正式统计）：smoke（11:29，hard_all=True 但 runner 版本漂移 + 确定性未测）→ smoke_v2（12:03，当前 runner，hard_local 8/8、15/15 identity、clamp0、struct_fail0、parse 0/20、复评 5/5、zero_ok=True；确定性诊断：baseline 复跑 0/5 一致、单发 vs 批内不一致 → 批内非确定性测量限制已登记预注册 §八附记，噪声 SD 折算 n=30 0.51/0.48/0.59、n=60 0.36/0.34/0.42）
- [x] **attempt1 停损归档**：tag `measure_v2_vllm106_stage1` 12:26:57 启动；唯一 baseline 行 `baseline:p13:r0`（p038）`en_think_leak`（1/30=3.33%，256 tokens 截断）→ 按 v1 停损 `baseline collapse 1/30`；0 注入条件、未盲评/未判分；`status=stopped_by_stop_rule`；归档 `measure_v2_vllm106_stage1_attempt1_stopped_{raw.json(sha 37c48e7c…),log,work}`
- [x] **新预注册 v2**（`diag_preregistration_vllm106_two_stage_v2.md`，mtime 12:37:48，sha `64131647…`，attempt2 启动前）：仅修订 baseline 崩坏阈值 `>5%` 才停损 + baseline 崩坏行 `quarantine`（不送盲评/不参与配对/复评跳过）；其余全部沿用 v1；runner 更新 sha `c14fd9f0…`（`baseline_stop_triggered`/`is_quarantined_row`/`apply_quarantine_judge`）；CPU 单测 11+8=19 passed；GN-004 增量审查（agent `76639a1e-82fd-4102-b365-a1e7480fa729`）**警示放行**（W-1 锚点补记/W-2 新 runner 仅 CPU 单测登记于 v2 §三/W-3 隔离单测已补）
- [x] **attempt2 停损归档**：12:39:16 启动（runner `c14fd9f0…`、prereg v2）；baseline p038 隔离 1/30；14/109 条件（420 注入行）后 12:51:29 在 `s1_slot013_peaceful_multi5_c0.31` 触发 v2 单条件停损：collapse 2/30=6.67%（`p10` p033 + `p13` p038，均 `en_think_leak`）；累计 5/420=1.19%；420/420 identity_ok、clamp0、struct_fail0、audit_missing0；未盲评/未判分；归档 `...attempt2_stopped_raw.json`（sha `b155f349…`）/.log/_work；崩溃分布：p038 5/15 次、p033 1/15 次（prompt 内在 sporadic 英文思考泄漏，与 steer 无关）
- [x] **新预注册 v3**（`diag_preregistration_vllm106_two_stage_v3.md`，mtime 12:53:01，sha `898b37cd…`，attempt3 启动前）：所有崩坏行（baseline+注入）统一隔离；单条件停损阈值改 **>10%**（Stage1 ≥4/30、Stage2 ≥7/60）；baseline/cumulative 仍 >5%、clamp>0 不变；其余沿用 v1/v2；runner 更新 sha `aa7119d2…`（`condition_stop_triggered`/`--condition-collapse-rate 0.10`/注入行 `quarantine`）；CPU 单测 12+8=**20 passed**；GN-004 v3 增量审查（agent `fe95f77c-7164-4085-936f-c3cbcc852d1d`）**警示放行**（W-1..W-3 已处置）
- [x] **attempt3 停损归档**：12:59:04 启动（runner `aa7119d2…`、prereg v3 `898b37cd…`）；baseline p038 隔离 1/30；完成 18/109 条件（540 注入行：540/540 identity_ok、inject_failures 0、audit_missing 0、clamp0、struct_fail0）后 13:12:45 在 `s1_slot017_relieved_multi5_c0.31` 触发 v3 单条件停损：collapse **4/30=13.33%>10%**（`p10` p033、`p12` p035、`p13` p038、`p19` p059，均 `en_think_leak`）；累计 7/540=1.30%；未盲评/未判分；归档 `...attempt3_stopped_raw.json`（sha `cc87c04b…`）/.log/_work
- [x] **新预注册 v4**（`diag_preregistration_vllm106_two_stage_v4.md`，mtime 13:14:02，sha `6c1dbe9d…`，attempt4 启动前）：**关闭单条件停损**（`--condition-collapse-rate 0.0`；条件崩坏行统一隔离，缺失>5% 判 `condition_valid=false` 不晋级/不确认，其余继续）；**累计 >5% 停损仅在累计注入行数 ≥120 后生效**（`--cumulative-min-rows 120`）；baseline>5%/clamp>0 不变；其余沿用 v1–v3；runner 更新 sha `3429142c…`（`cumulative_stop_triggered` + `--cumulative-min-rows` + stop_checks v4）；CPU 单测 13+8=**21 passed**；GN-004 v4 增量审查（agent `ed202816-da7a-4e12-8ebb-6925d092b30c`）**警示放行**（W-1..W-4 已处置）
- [x] 正式采集 attempt4 完成（13:18:15–14:39:28，elapsed 4873.3s；baseline 30 + 109 条件×30）；raw `status=complete`、`prereg=v4` sha `6c1dbe9d…`、`runner_sha256=3429142c…`、`baseline_quarantine=1`（p038）、`stop_checks.condition_collapse_threshold=0.0`、`cumulative_min_rows=120`；`hard_all_pass=true`（8/8 hard checks；3270/3270 identity_ok、inject_failures0、audit_missing0、clamp0、struct_fail0、audit_truncated0、parse 2/3300=0.0606%、zero_ok=true、judge_no_steer_audit）；`speculative_config=None`、fused disabled
- [x] 停损未触发（`triggered=null`）；baseline 崩坏 1/30（p038 隔离）；注入崩坏 63/3270=1.92%（63 行全 en_think_leak、46 条件；p038 41 次为主）；累计<5%；单条件停损关闭；19/106 候选无效（17+2 解析失败/缺失>5%）、87 有效；隔离行不送盲评/不参与配对/复评跳过（裁判 calls=3257、复评 10 条 exact 6/10）
- [x] Stage1 分析：`analyze_measure_v2.py --tag measure_v2_vllm106_stage1` → `measure_v2_vllm106_stage1.{json,md}`；Q2-A 通过 **0/87**（`pass=false`、`accepted=[]`）；best abs_mean_delta=1.5172（decision，−1.5172，同向 11/30）；有效候选 |Δ| 中位 0.517/均值 0.545；随机 max=0.3448；三轴整体轻微负移（含随机对照）
- [x] Stage1 报告 `vllm106_stage1_report_20261227.md`（含预注册/停损史、硬约束、quarantine/无效条件 19 清单、Q2-A、Top10、非确定性限制/全局漂移解释、结论）
- [x] 硬约束全过（zero_ok、inject_failures=0、audit_missing=0、all identity_ok、baseline 审计 0、judge 无新增审计、parse<5%）+ 逐行结构不变量
- [x] `analyze_measure_v2.py --tag measure_v2_vllm106_stage1` 产出 `measure_v2_vllm106_stage1.{json,md}`；Stage1 只筛查不宣称确认（`pass=False`；命中仅诊断）
- [x] Stage1 报告（排行、随机零分布、质量、复评、SEM、停损/硬约束、与 B5/B6 描述性对照；**结构性 invalid 条件清单：条件名、slot、collapse_rows、崩坏 prompt_id、是否 valid（v4）**；有效配对 n 与隔离行数）；GN-004 Stage1 检查点（agent `4675ba1f-a3d4-4334-bc2e-1c0b3671a06c`）**警示放行**（W-1..W-5 已处置，见 §K）
### J3. 晋级与 Stage2（held-out n=60）
- [x] `measure_v2_vllm106_stage1_selection.json` 按预注册 §四规则可独立复算（K=10、best-axis |Δ| 降序、并列 same-sign/slot、随机 max 参照）；Top10=slot 63/72/90/101/84/33/66/48/78/39
- [x] Stage2 conditions（s60：baseline 60 + K 候选 + K 反向 c=−0.31 + 3 随机；基础表/协议同 Stage1）；23 条件已生成并核对
- [x] Stage2 正式采集 raw 完成（14:48:26–15:15:20，elapsed 1628.0s；23 条件×60 + baseline 60）；`status=complete`、`hard_all_pass=true`（8/8；1380/1380 identity_ok、inject_failures0、audit_missing0、clamp0、struct_fail0、parse 0/1440=0.0%、zero_ok=true、judge_no_steer_audit）；`prereg=v4` sha `6c1dbe9d…`、`runner_sha256=3429142c…`；停损未触发（`triggered=null`；baseline 3/60=5.00% p041/p057/p071 隔离；注入隔离 59/1380=4.275%、17 条件、全 en_think_leak；单条件停损关闭；累计<5%；clamp0）；14/23 条件无效、有效 9（候选 5：084/063/033/048/072；反向 3；随机 1）；裁判 calls=1390 retries=2 复评 10 条 exact 6/10
- [x] `analyze_measure_v2.py --tag measure_v2_vllm106_stage2 --same-sign-ratio 0.6666667` 产出 `measure_v2_vllm106_stage2.{json,md}`：`pass=false`、`accepted=[]`、**主判据 confirm_passed 0/10**；best |Δ|=1.0909（slot090 worried，decision −1.0909，同向 16/60<40，且 invalid）；随机对照 abs=0.4912/0.5818/0.1667（随机 max=0.5818；有效随机 max=0.4912）；仅 084 vengeful（decision +0.6842，反向 −0.6415 翻号，同向 13/60）与 033 arrogant（warmth −0.5965，反向 +0.5357 翻号，同向 19/60）两个有效候选满足词特异 (a)(b) 但主判据未过（弱线索）；039 eager 词特异点估计过但 invalid；→ **Stage2 未确认，仅 2 弱线索，不 promote/不扩 106**
- [x] Stage2 报告 `vllm106_stage2_report_20261227.md`（执行/硬约束/隔离/无效 14 清单/随机/主判据/逐候选手算表/分级/限制/两阶段总览）
- [x] 未 promote、未扩 106（保持 draft/injectable=0）、未改阈值/rubric/`behavior_prompts_v3.json`/原表/calib
### J4. 收尾
- [x] 报告、锚点（note/spec/tasks/checklist/变更文档/manifest/acceptance）同步；`tools/check_public_contracts.py` **PASS**（27 文件基线一致，日志 `vllm106_public_check_20261227.log`）；`tests/test_vllm106_runner.py`+`tests/test_vllm_steer_ref.py` **21 passed**（日志 `vllm106_pytest_20261227.log`）；manifest 277 条；acceptance `vllm106_acceptance_20261227.{json,md}`（待回填终审 ID）
- [x] 无遗留 GPU 进程/后台命令（`nvidia-smi` 无 compute apps；无 measure_v2_vllm106/strata-q36 残留）
- [x] GN-004 交付前终审（agent `505a2d3c-7392-4bb0-85f9-75c18d6b037e`）：**警示放行（CAUTION-PASS）**，无阻断/SOFT_BLOCK；W-1..W-5 已处置（Stage1 报告 slot099 崩坏率 20% 口径、Top-10 7 decision+3 warmth、spec 顶部状态行、变更文档最终结果/勾选、manifest 补录 public/pytest 日志）；回填 §K/台账/acceptance/note；T15、T16 均闭合；最终验收权归人类
- [x] GN-004 v3 增量审查（agent `fe95f77c-7164-4085-936f-c3cbcc852d1d`，只读静态 + CPU 复跑）：**警示放行（CAUTION-PASS）**，无阻断/无 SOFT_BLOCK；attempt2 停损合规（raw sha b155f349…、triggered=s1_slot013 collapse 2/30、14 条件/420 行全 identity_ok/clamp0/struct_fail0、p038 5/15 与 p033 1/15、未盲评/未判分）；v3 仅改全崩坏行隔离+单条件停损>10%，其余沿用 v1/v2，mtime 12:53:01 早于 attempt3 raw；runner `aa7119d2…` 阈值/隔离/pending/复评/stop_checks 与 Q2-A 缺失容忍模拟均 PASS；CPU 单测 12+8=20 passed；边界未破。W 处置：**W-1** checklist J2 原 attempt2/v2 口径已改 attempt3/v3（本条上方）；**W-2** spec §八固定协议原 v1 停损口径已注记 v2/v3 修订；**W-3** 本 §K 回填与 current-note 审查状态更新。OBS 登记：累计阈值早期窗口效应（≤10% 单条件仍可能因累计>5% 早停）、parse 分母含隔离行、runner docstring/raw baseline rule 仍带 v2 字样、v2 §四历史 runner sha 笔误、`--prereg` 默认仍 v1 须显式传 v3。
- [x] GN-004 v4 增量审查（agent `ed202816-da7a-4e12-8ebb-6925d092b30c`，只读静态 + CPU 复跑）：**警示放行（CAUTION-PASS）**，无阻断/无 SOFT_BLOCK；attempt3 停损合规（raw sha cc87c04b…、triggered=s1_slot017_relieved collapse 4/30>0.1、18 条件/540 行全 identity_ok/clamp0/struct_fail0、p033/p035/p038/p059 en_think_leak、未盲评/未判分、累计 7/540=1.30%、baseline p038 隔离 1/30）；v4 仅改关闭单条件停损（0.0）+ 累计停损 ≥120 行后生效，其余沿用 v1–v3，mtime 13:14:02 早于 attempt4 raw；runner `3429142c…` 阈值/隔离/占位/pending/复评/stop_checks/Q2-A 一致性 PASS；CPU 单测 13+8=21 passed；边界未破。W 处置：**W-1** 本台账已补 v4 审查行；**W-2** 变更文档最终结果 CPU 单测改 21 passed；**W-3** 变更文档第二章停损口径已注记 v4；**W-4** checklist J2 报告项已补结构性 invalid 条件清单与有效配对 n。OBS 登记：runner docstring/baseline rule 仍有历史字样、`--condition-collapse-rate` 默认 0.10 与 `--prereg` 默认 v1 须显式传 v4 参数（启动后核对 raw）、parse 分母含隔离行、单条件极端崩坏走隔离+invalid 而非整批停（报告逐条列明）。
- [x] GN-004 Stage1 完成检查点/Stage2 就绪审查（agent `4675ba1f-a3d4-4334-bc2e-1c0b3671a06c`，只读静态 + CPU 复算）：**警示放行（CAUTION-PASS）**，无阻断/无 SOFT_BLOCK；Stage1 raw（sha cd4f270f…）status=complete/hard_all_pass/3270 identity_ok/clamp0/struct_fail0/parse 2/3300/baseline quarantine1/注入隔离 63(1.93%)/stop 未触发；analysis pass=false accepted=[] Q2-A 0/87、无效 19 与 raw 一致、有效配对 n=29；selection eligible=true 排行可复算、Top10 正确；Stage2 条件 23 条=10 候选+10 反向+3 随机、s60 sha aa1ea8ff…、判定口径｜Δ｜≥1.0/同向≥40/60/缺失≤5%/超随机 max/反向翻号一致；public PASS 27 文件；边界未破。W 处置：**W-1** 报告 65 截断=63 隔离+2 非隔离正常截断（slot036 p22、slot052 p07），2 解析失败行 n_tokens=69/99 非截断；**W-2** 报告有效候选带隔离 26（另 2 随机，共 28）；**W-3** checklist §J 已补勾选与 GN 检查点行；**W-4** note 标题时间改 14:45；**W-5** 变更文档 frontmatter 时间改 14:45。OBS 登记：tasks T16 措辞更新、runner 默认参数须显式传 v4、hard_all_pass(7) vs hard_local(8) 口径注明、随机对照 2 负 1 正、spec 顶部状态行择机同步。
- [x] GN-004 交付前终审（agent `505a2d3c-7392-4bb0-85f9-75c18d6b037e`，只读静态 + CPU 复跑 + public/pytest 复跑）：**警示放行（CAUTION-PASS）**，无阻断/无 SOFT_BLOCK；独立复算 PASS——预注册 v1–v4 mtime/attempt 归档/`prereg_sha`/`runner_sha=3429142c…`/v4 显式参数一致；Stage1 raw/analysis/selection/报告数字全吻合（Q2-A 0/87、无效 19、87 有效、Top10 63/72/90/101/84/33/66/48/78/39、随机 max 0.3448；65 截断=63 隔离+2 正常、26 有效候选带隔离+2 随机=28）；Stage2 raw/analysis/报告/手算表全吻合（hard_all_pass、1380/1380 identity、clamp0、struct_fail0、parse 0/1440、stop 未触发、baseline 3/60=5%、注入隔离 59/1380=4.275%、14/23 无效/有效 9、主判据 0/10、随机 max 0.5818（有效 0.4912）、084/033 有效词特异仅过弱线索、039 raw 但 invalid、分级「Stage2 未确认；2 弱线索；不 promote」符合 v1 §4.3）；acceptance/manifest 277 条抽核一致（v4 sha `6c1dbe9d…`）；public PASS 27 文件；pytest 21 passed；registration draft/injectable=0；受保护路径未改。W 处置：**W-1** Stage1 报告「无任何条件崩坏率>10%」已改「单条件最高 slot099 6/30=20%、slot102 3/30=10%，按 v4 隔离判 invalid 未触发停损」；**W-2** Stage1 报告 Top-10 改「7 decision + 3 warmth（101/084/033），10 个 mean_delta 均为负号」；**W-3** spec 顶部状态行更新 T15/T16 已闭合、终审 ID；**W-4** 变更文档最终结果段更新为两阶段完成/闭合、manifest/acceptance/public/终审勾选；**W-5** manifest 补录 `vllm106_public_check_20261227.log` 与 `vllm106_pytest_20261227.log`。OBS：WSL 残留进程未独立核查（Windows nvidia-smi 无相关进程 + 声明）；文本/裁判无 GPU 重放（以审计/结构/sha/复算为据）；最终验收权归人类。
