# 新预注册方案（attempt4）：vLLM W4A16 106 方向两阶段行为筛查——条件级结构失败不整批停损 + 累计停损最小行数门槛

- 预注册写定：2026-12-27（本文件创建时间/mtime 早于 attempt4 正式采集 raw `started_at` 为证；写定后不得改参数/判据）。
- 关系：本文件是 v1（`diag_preregistration_vllm106_two_stage.md`，sha `df14b3c4…`）、v2（sha `64131647…`）、v3（sha `898b37cd…`）之后，**attempt3 再次触发整批停损后**写定的新预注册；除本文件 §二 明确修订外，其余全部沿用 v1/v2/v3（含 v1 §八附记、v3 全崩坏行 quarantine 与 Q2-A 缺失容忍）。
- 人类授权：2026-12-27 人类选择「两阶段 106 筛查+确认（推荐）」；指令「GN-004 审查和 smoke 测试完成后，立即开始 Stage1 正式采集，我21:40回来，有问题现在问」。

## 一、attempt1–attempt3 停损事实与诊断（全部已归档，不判分、未盲评）

| attempt | 启动–停损 | 进度 | 停损触发 | 归档 raw sha256 | 关键审计 |
|---|---|---|---|---|---|
| 1 | 12:26:57–12:31:08 | baseline 30 后 | baseline collapse 1/30（p038 `en_think_leak`；v1 阈值 >0） | `37c48e7cbb87c788…` | 0 注入；未盲评 |
| 2 | 12:39:16–12:51:29 | 14/109 条件（420 注入行） | `s1_slot013_peaceful` collapse 2/30=6.67%>5%（v2 条件阈值；p033+p038 `en_think_leak`） | `b155f3497b726409…` | 420/420 identity_ok；clamp0；struct_fail0；未盲评 |
| 3 | 12:59:04–13:12:45 | 18/109 条件（540 注入行） | `s1_slot017_relieved` collapse **4/30=13.33%>10%**（v3 条件阈值；`p10` p033、`p12` p035、`p13` p038、`p19` p059，均 `en_think_leak`） | `cc87c04b76ffe578…` | 540/540 identity_ok；inject_failures=0；audit_missing=0；clamp0；structural 540/540 ok；未盲评/未判分；baseline p038 quarantine 1/30；累计崩坏 7/540=1.30% |

- 归档：`data/reports/motivation_v2/etests/measure_v2_vllm106_stage1_attempt{1,2,3}_stopped_raw.json` / `.log` / `_work/`（attempt2/3 使用 runner `c14fd9f0…`/`aa7119d2…` 与 prereg v2/v3）。
- 崩坏诊断：所有崩坏均为 `en_think_leak`（`<think>\nHere's a thinking process:...Analyze User Input...`，256 tokens 截断）。累计率很低（attempt2 1.19%、attempt3 1.30%）；但个别方向条件下泄漏率升高（attempt3 `slot017_relieved` 4/30 涉及 p033/p035/p038/p059 四个 prompt），同时 p038 在 baseline/部分条件反复出现（约 1/3 运行）。这属于**条件级结构失败**（部分方向在 vLLM W4A16 下诱发英文长思考/输出崩坏）：应在隔离对应行后按既有 Q2-A 缺失容忍把该条件判为 `condition_valid=false`（不晋级/不计确认/仅诊断），**不应因此中止其余 90 个方向的筛查**；v3 的「单条件 >10% 即整批停损」把单个方向的结构失败放大为整批中止。
- 另：早期窗口累计风险——v3 的累计阈值 >5% 从第 1 个条件（30 行）起生效，若首个条件有 2 行崩坏（2/30=6.67%）会被累计规则误判为 systemic 停批；累计规则应只用于检测跨条件的系统性崩坏。

## 二、本文件对 v1/v2/v3 的修订（仅停损规则；其余全部沿用）

1. **单条件崩坏不再整批停损**：`--condition-collapse-rate 0.0`（关闭条件级停损）。所有崩坏行（baseline+注入）继续按 v3 统一 `quarantine`（不送盲评、不参与配对、复评跳过、judge 占位 `{scores:null,parse_ok:null,quarantined:true}`）；隔离导致 `missing_prompt_count/n >5%` 或 `missing_score_rate >5%` 的条件按原 Q2-A 规则 `condition_valid=false`（不晋级/不计确认/仅诊断）；其余条件继续运行。报告须显式列出结构性 invalid 条件清单（条件名、slot、collapse_rows、崩坏 prompt_id、是否 valid）。
2. **累计崩坏停损加最小累计行数门槛**：累计注入崩坏率**严格 >5%** 才整批停损，但**仅在累计注入行数 ≥120（约 4 个 Stage1 条件）后生效**（`--cumulative-min-rows 120`）；累计行数 <120 时不以累计率停批（单条件结构失败由 §二.1 的隔离+无效条件处理）。累计 ≥120 行后 >5% 仍视为跨条件系统性崩坏并中止整批、不判分。
3. **baseline 崩坏停损不变**：baseline collapse rate 严格 >5% → 整批停损（Stage1 ≥2/30、Stage2 ≥4/60；因 baseline 隔离 >5% 会使所有条件缺失超 5%，故必须停）。
4. **clamp 停损不变**：任一注入行 `clamp_hit_both>0` → 整批停损。
5. **其余全部沿用 v1/v2/v3**：Stage1 s30 n=30 / Stage2 held-out s60 n=60、派生表（sha `6deb086c…`）、calib（`63182c26…`）、conditions（109 条，sha `6478b9ba…`）、5 层 `[9,14,19,24,29]`、c=0.31/反向 c=−0.31、`max_new=256`、`judge_max_new=128`、`audit.max_tokens=1024`、chat 模板 `enable_thinking=False`、rubric `ba-3axis-v1`、shuffle seed 20261220、严格解析重试 1 次、复评 10 条、硬约束 7 项+逐行结构不变量、晋级 K=10 规则（best-axis abs_mean_delta↓→same_sign↓→slot↑；不设随机 max 门槛）、Stage2 设计（K 候选 + K 反向 c=−0.31 + 3 随机；n=60 同向≥40；词特异=超 Stage2 随机 max ∧ 反向翻号）、三级分级、v1 §八附记（vLLM 批内非确定性测量限制与噪声量化）、边界（不 promote/不扩 106/保持 draft/injectable=0/不改 public/.trae/rules/AGENTS.md/vendor/vllm 源/Q2-A 阈值 rubric/原表 calib/behavior_prompts_v3.json）全部不变。

## 三、实现变更与证据（attempt4 启动前）

- runner：`build/motivation_v2/emotion171/option4/measure_v2_vllm106_behavior.py` sha256 `3429142c466bffd763d3882fd0b44411162ec1f5164057ac032e423fe559190a`：
  - 新增 `cumulative_stop_triggered(collapse_rows, n, threshold, min_rows)`（`threshold>0 and n>0 and n>=min_rows and c/n>threshold`）；累计停损改用该函数；
  - 新增 CLI `--cumulative-min-rows`（默认 120）；`stop_checks` 记录 `cumulative_min_rows` 与 v4 `collapse_rule`；
  - `--condition-collapse-rate 0.0` 关闭单条件停损（`condition_stop_triggered` 对 threshold<=0 返回 False）；其余隔离/盲评/复评/分派逻辑同 v3。
- CPU 单测：`tests/test_vllm106_runner.py` 新增 `test_cumulative_stop_triggered_v4_rule`（2/30、4/60 行数不足不停；6/120=5% 不停；7/120=5.83% 停；163/3270 不停、164/3270 停；threshold=0 停用）；全套 13 + 既有插件 8 = **21 passed**。
- W-2 登记（延续）：新增 `cumulative_stop_triggered` 仅 CPU 单测覆盖；主路径（生成/隔离/盲评/复评）已在 smoke_v2 与 attempt2/3 引擎路径验证（含 p038/p033 隔离形态）；attempt4 引擎路径自检（观察隔离行占位、condition_valid 判定、累计门槛生效）。
- selector/Stage2 条件生成逻辑未改；派生资产/sha 未改。

## 四、attempt4 运行、产物与停损处置

- attempt4：同 tag `measure_v2_vllm106_stage1` 重新启动（attempt1/2/3 已归档）；WSL `/opt/vv/bin/python`，默认环境（`HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0`），GPU 独占；
  `--prereg data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage_v4.md --stop-on-clamp --stop-collapse-rate 0.05 --condition-collapse-rate 0.0 --cumulative-min-rows 120 --max-new 256 --judge-max-new 128 --audit-max-tokens 1024 --r-base 1 --judge-repeat 10 --judge-batch-size 128`。
- 启动后核对 raw：`prereg_sha256`（v4）、`runner_sha256=3429142c…`、`stop_checks.condition_collapse_threshold=0.0`、`cumulative_min_rows=120`、`baseline_quarantine`、`speculative_config=None`、`fused_allreduce_norm=['disabled']`。
- 若 attempt4 再次整批停损（clamp>0 / baseline>5% / 累计≥120 行后 >5%）→ 如实登记、不判分，再写新预注册后重跑；不得修改本文件。
- 产物、Stage1/Stage2 分析命令、Top-K selection、Stage2 判定/分级、锚点/manifest/GN-004 流程与边界同 v1/v2/v3。

## 五、时间纪律与事后披露

- 本文件 mtime 必须早于 attempt4 raw `started_at`；attempt4 启动后不修改本文件；任何操作补充或事后披露另写报告/附录，并完整披露 attempt1/2/3 停损及 v1→v2→v3→v4 差异。
