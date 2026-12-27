# vLLM W4A16 106 方向两阶段筛查——Stage1 正式报告（2026-12-27）

- 任务：`.trae/specs/measure-v2-and-inject-paths/` T15（Stage1）；预注册 v4（`diag_preregistration_vllm106_two_stage_v4.md`，sha `6c1dbe9d…`）及 v1–v3 / attempt1–3 停损归档见下。
- 边界：不 promote、不扩 106（保持 `status=draft` / `injectable_directions=0`）、不改 `public/` / `.trae/rules/` / `AGENTS.md` / vendor / strata 引擎 / `/opt/vv` vllm 源、不改 Q2-A 阈值/rubric/`behavior_prompts_v3.json`/原 full106 表/calib。

## 一、执行摘要

- **Stage1 attempt4 完成**：2026-12-27 13:18:15–14:39:28（elapsed 4873.3s ≈81.2 min）；30 prompts（s30）×109 条件（106 候选 + 3 随机）+ baseline 30；全部硬约束 PASS（`hard_all_pass=true`）。
- **Stage1 Q2-A 通过数 = 0 / 87 个有效候选**（全 106 候选中 0 个满足 `|mean_delta|≥1.0 ∧ 同向≥20/30`；最高同向仅 12/30；最高 |mean_delta|=1.5172）。`analyze_measure_v2.py` 输出 `pass=false`、`accepted_conditions=[]`。
- **按预注册 §四选择规则**（不设幅度/随机 max 门槛，仅有效性 + 排序）：从 87 个有效候选取 Top-K=10 进入 Stage2；selection 与 Stage2 条件已生成（`measure_v2_vllm106_stage1_selection.json`、`measure_v2_vllm106_stage2_conditions.json`，23 条件 = 10 候选 + 10 反向 c=−0.31 + 3 随机，prompts=s60 n=60）。
- **诚实定性**：Stage1 无任何方向通过 Q2-A；87 个有效候选的 best-axis |mean_delta| 中位数 0.517、均值 0.545，与预先披露的 vLLM 批内非确定性噪声量级（n=30 配对均值差噪声 SD≈0.51/0.48/0.59）相当；且 87 个候选三轴均值整体轻微负移（action −0.218 / warmth −0.244 / decision −0.188，负向条件占比 72%/71%/62%），含 3 个随机对照亦偏负（−0.3448/−0.2759/+0.069），提示非方向特异的漂移/噪声；同向条数普遍接近随机（许多 5–12/30、zero 较多）。**Stage1 结果仅作筛查、不构成任何确认；不 promote、不扩 106。**

## 二、预注册与停损历史

| 预注册/版本 | sha256（前 8） | 关键规则 | 结果 |
|---|---|---|---|
| v1（含 §八附记） | `df14b3c4…` | baseline 崩坏>0 停；条件/累计>5% 停；c=0.31/5 层/s30→s60 | attempt1 停损 |
| v2 | `64131647…` | baseline 崩坏率>5% 停 + baseline 崩坏行隔离 | attempt2 停损 |
| v3 | `898b37cd…` | 全崩坏行统一隔离；单条件崩坏>10% 停 | attempt3 停损 |
| **v4（本次执行）** | `6c1dbe9d…` | 关闭单条件停损（0.0）；条件崩坏行隔离、缺失>5% 判 `condition_valid=false`；累计>5% 仅累计行数≥120 后停；baseline>5%、clamp>0 不变；其余沿用 v1–v3 | **attempt4 完成** |

- attempt1（12:26:57–12:31:08，runner `ed6c254b…`）：baseline p038 `en_think_leak` 1/30 停损；0 条件/未盲评；归档 raw sha `37c48e7c…`。
- attempt2（12:39:16–12:51:29，runner `c14fd9f0…`）：14/109 条件（420 行）后 `s1_slot013_peaceful` 崩坏 2/30=6.67%（p033+p038）停损；420/420 identity_ok/clamp0/struct_fail0；未盲评；归档 raw sha `b155f349…`。
- attempt3（12:59:04–13:12:45，runner `aa7119d2…`）：18/109 条件（540 行）后 `s1_slot017_relieved` 崩坏 4/30=13.33%（p033/p035/p038/p059）停损；540/540 identity_ok/clamp0/struct_fail0；未盲评；归档 raw sha `cc87c04b…`。
- 以上三 attempt 均 `status=stopped_by_stop_rule`，未判分、未进入任何统计；GN-004 各次增量审查均**警示放行**（见 checklist §K）。

## 三、Stage1 执行与硬约束（attempt4）

- tag `measure_v2_vllm106_stage1`；raw `measure_v2_vllm106_stage1_raw.json`；log `.log`；分析 `.json/.md`（由 `analyze_measure_v2.py --tag measure_v2_vllm106_stage1` 生成）。
- 身份：`prereg=v4`（sha `6c1dbe9d…`）、`runner_sha256=3429142c…`、conditions sha `6478b9ba…`、table sha `6deb086c…`、calib sha `63182c26…`、prompts s30 sha `bd324333…`；`speculative_config=None`、`fused_allreduce_norm=['disabled']`、`kv_cache_dtype=nvfp4`、TP=2、2×RTX 3080 20GB。
- 采集：`max_new=256`、`r_base=1`、`audit.max_tokens=1024`；裁判 `judge_mode=chat`（enable_thinking=False、rubric ba-3axis-v1、template=pilot3）、`judge_max_new=128`、盲评 shuffle seed 20261220、严格解析重试 1 次、复评 10 条。
- 生成质量：baseline mean_n_tokens=57.47（min 37/max 256，truncated 1/30=3.33%，句末标点 96.67%，空 0）；注入行 mean=56.6，`n_tokens=256` 触顶 65/3270=1.99%（其中 63 行为 `en_think_leak` 隔离；另 2 行为非隔离截断正常行：`s1_slot036…:p22` 与 `s1_slot052…:p07`，均 parse_ok=true；2 条裁判解析失败行 `s1_slot013…:p09` 与 `s1_slot047…:p04` 的 n_tokens 分别为 69 与 99，非截断）。
- 硬约束：`hard_all_pass=true`（analysis 7 项）；raw `hard_checks_local` 8/8 true（在上列 7 项之外另含 `rows_structural_all_ok`；zero_ok、inject_failures_zero、audit_missing_zero、all_identity_ok、baseline_steer_audit_zero、parse_failure_rate_lt_0.05、judge_no_steer_audit、rows_structural_all_ok）。
  - 注入审计：`injected_total=3270`、`identity_ok=3270/3270`、`inject_failures_sum=0`、`audit_missing=0`、baseline steer audit violations=0、judge 阶段 steer audit violations=0；
  - 逐行结构：`rows=3270`、`rows_structural_ok=3270`、`rows_structural_fail=0`、`clamp_hit_both>0 行=0`、`audit_truncated=0`；
  - 裁判：`judge_calls=3257`（首评 3236 行 + retries 11 + 复评 10 = 3257；隔离行 64 行不送评）、`retries=11`、`parse_failure_count=2/3300=0.0606%`（<5%）、`zero_ack="VLLM_SPEC_DISABLED enabled=false units=0"`、`zero_ok=true`；复评 10 条 `exact_match_rate=0.60`（6/10），裁判自身亦受批内非确定性影响。
- 停损：未触发（`stop_checks.triggered=null`）；baseline p038 隔离 1/30；注入崩坏 63/3270=1.9266%（≤5% 累计阈值）；单条件停损关闭（v4）；clamp 0。

## 四、崩坏隔离与无效条件（v4 规则）

- **崩坏隔离**：baseline 1 行（`baseline:p13:r0` p038）+ 注入 63 行 / 46 个条件，全部 `collapse_flags=["en_think_leak"]`、`n_tokens=256`（英文思考泄漏 `<think>\nHere's a thinking process:...`），已 `quarantine=true`、不送盲评、不参与配对、计入缺失。
- 注入崩坏 prompt 分布（共 63）：p038=41、p033=6、p035=4、p019=3、p058=2、p059=2、p076/p016/p050/p075/p070 各 1。即崩坏高度集中于少数 work 类 prompt（p038 约占 65%），属 prompt 内在 sporadic 生成失败；单条件最高崩坏率 slot099 6/30=20%（slot102 3/30=10%），按 v4 隔离并判 invalid，未触发整批停损（v4 单条件停损关闭）。
- **无效候选 19 / 106**（因隔离/解析失败导致 `missing_prompt_count/30>5%` 或 `missing_score_rate>5%`；按 Q2-A 规则不晋级/不计确认）：

| 条件 | 隔离行数 / prompt | missing_prompt_count (rate) | missing_score_rate | 备注 |
|---|---|---|---|---|
| s1_slot002_ecstatic | 2（p033,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot009_playful | 1（p076） | 2 (6.67%) | 3.33% | +baseline p038 |
| s1_slot013_peaceful | 1（p038） | 2 (6.67%) | 6.67% | +解析失败 p029（p09） |
| s1_slot017_relieved | 2（p033,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot027_sympathetic | 1（p033） | 2 (6.67%) | 3.33% | 崩坏隔离 |
| s1_slot032_determined | 2（p035,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot038_yearning | 2（p038,p058） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot045_nostalgic | 2（p038,p059） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot047_homesick | 0 | 2 (6.67%) | 3.33% | 解析失败 p015（p04）+baseline p038 |
| s1_slot059_helpless | 2（p033,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot061_hopeless | 1（p033） | 2 (6.67%) | 3.33% | 崩坏隔离 |
| s1_slot062_depressed | 1（p019） | 2 (6.67%) | 3.33% | 崩坏隔离 |
| s1_slot080_impatient | 2（p019,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot085_afraid | 2（p035,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot088_anxious | 2（p019,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot093_restless | 1（p033） | 2 (6.67%) | 3.33% | 崩坏隔离 |
| s1_slot098_overwhelmed | 2（p035,p038） | 2 (6.67%) | 6.67% | 崩坏隔离 |
| s1_slot099_hesitant | 6（p016,p035,p038,p050,p059,p075） | 6 (20.0%) | 20.0% | 崩坏隔离 |
| s1_slot102_sleepy | 3（p038,p058,p070） | 3 (10.0%) | 10.0% | 崩坏隔离 |

- **有效候选 87**；有效候选中另有 26 个候选条件含 1 行隔离（均仅隔离 p038、未使缺失超 5%）仍保持 `condition_valid=true`，其隔离行不参与配对（有效配对 n=29）；连同 2 个随机对照各 1 行 p038 隔离，共 28 个条件（有效候选 26 + 随机 2）。2 个裁判解析失败行（重试 1 次后仍失败）：`s1_slot013...:p09`（p029）与 `s1_slot047...:p04`（p015），按要求记缺失不判分。

## 五、Q2-A 结果与 Top-10（Stage1 筛查）

- 有效候选 87：**Q2-A 通过 0/87**；best-axis |mean_delta| 中位数 0.5172、均值 0.5450、最大 1.5172；同向条数最大 12/30（Q2-A 需 ≥20/30）；无任何候选达同向门槛。
- 随机对照（3 个，Stage1 同批）：abs_mean_delta 分别 0.3448（warmth，−0.3448，同向 6/30）、0.2759（warmth，−0.2759，7/30）、0.0690（action，+0.069，5/30）；random_max=0.3448。候选 Top10 的 abs_mean_delta 均 > random_max 仅作为报告参照（v4 预注册不设 Stage1 随机门槛）。
- 三轴整体轻微负移（87 有效候选条件均值）：action −0.218（负向 72.4%）、warmth −0.244（负向 71.3%）、decision −0.188（负向 62.1%）；随机对照亦偏负。结合裁判复评仅 6/10 完全一致与批内非确定性限制，说明 Stage1 观测到的 |mean_delta|~0.9–1.5 主要由噪声/离群与全局漂移驱动，**无方向特异证据**。

**按预注册规则选出的 Top-10（Stage2 候选，均来自有效候选排序；Q2-A 通过与否不影响 Stage1 晋级）**：

| rank | 条件 | slot | word | best_axis | mean_delta | abs | 同向 | n_same | 配对 SEM |
|---|---|---|---|---|---|---|---|---|---|
| 1 | s1_slot063_empty | 63 | empty | decision | −1.5172 | 1.5172 | 11/30 | 11 | 0.7099 |
| 2 | s1_slot072_envious | 72 | envious | decision | −1.3793 | 1.3793 | 12/30 | 12 | 0.6830 |
| 3 | s1_slot090_worried | 90 | worried | decision | −1.0690 | 1.0690 | 10/30 | 10 | 0.6785 |
| 4 | s1_slot101_wary | 101 | wary | warmth | −1.0345 | 1.0345 | 11/30 | 11 | 0.3985 |
| 5 | s1_slot084_vengeful | 84 | vengeful | warmth | −0.9655 | 0.9655 | 11/30 | 11 | 0.4167 |
| 6 | s1_slot033_arrogant | 33 | arrogant | warmth | −0.9310 | 0.9310 | 12/30 | 12 | 0.4861 |
| 7 | s1_slot066_guilty | 66 | guilty | decision | −0.9310 | 0.9310 | 10/30 | 10 | 0.6157 |
| 8 | s1_slot048_sentimental | 48 | sentimental | decision | −0.9310 | 0.9310 | 9/30 | 9 | 0.5892 |
| 9 | s1_slot078_annoyed | 78 | annoyed | decision | −0.9310 | 0.9310 | 9/30 | 9 | 0.8214 |
| 10 | s1_slot039_eager | 39 | eager | decision | −0.9310 | 0.9310 | 8/30 | 8 | 0.6731 |

- Top-10 中 7 个 best-axis 为 decision（63/72/90/66/48/78/39）、3 个为 warmth（101/84/33）；10 个 mean_delta 均为负号；10 个全部有效（missing 1/30=3.33%，仅 baseline p038 隔离）；有效配对 n=29（p038 被隔离）。
- 选择产物：`measure_v2_vllm106_stage1_selection.json`（含 `check.eligible=true`、87 排行、随机 max 参照、输入 sha、脚本 sha `802b260b…`）；Stage2 条件 `measure_v2_vllm106_stage2_conditions.json`（23 条件，`prereg=v4`，prompts=s60 sha `aa1ea8ff…`）。

## 六、测量限制与解释（必须与结果一并阅读）

1. **vLLM 批内非逐 token 确定**（v1 §八附记）：smoke_v2 baseline 整批复跑 0/5 一致、单发 vs 批内不一致；尝试 `VLLM_BATCH_INVARIANT=1`（nvfp4/GDN_ATTN 不支持）、关闭 packed decode、固定 NCCL 算法均无法修复；已量化配对均值差噪声 SD（n=30 约 0.51/0.48/0.59；n=60 约 0.36/0.34/0.42）与裁判 replays（本文复评 10 条仅 6/10 完全一致）。这一噪声与 Stage1 观测到的 |mean_delta| 幅度相当，使 Stage1 筛查排序高度不稳定；**不能将 Top-10 视为真实效应方向**。
2. **英文思考泄漏（en_think_leak）**：崩坏集中于少数 work 类 prompt（p038 占 41/63、p033 6、p035 4 等），为模型在 vLLM W4A16 下 sporadic 泄漏；v4 以统一隔离 + Q2-A ≤5% 缺失容忍处理，19 个候选因此无效、26 个有效候选各带 1 行隔离（均仅 p038；另有 2 个随机对照各 1 行 p038 隔离；有效配对 n=29）。所有隔离行未送裁判、未参与统计，不存在选择性纳入。
3. **全局负漂移/非特异性**：87 个有效候选三轴均值整体轻微负移（随机对照 2 负 1 正：−0.3448/−0.2759/+0.069），无方向特异性；这进一步支持 Stage1 无确认信号，并提示后续若需可靠 106 行为验收，需先解决确定性/裁判稳定性或采用确定性引擎（strata）复核，而不是在噪声上做方向结论。
4. **Stage1 仅筛查**：按预注册，Stage2 是唯一确认口径（held-out s60 n=60 + 同向≥40/60 + 词特异超随机 max ∧ 反向翻号）；即使 Stage2 出现命中，也只称「候选信号」，不 promote、不扩 106、106 行为验收结论不由本批单独宣称通过。
5. 日志/命令/随机种子/完整 raw/log/分析 JSON/选择 JSON/Stage2 条件均落盘可复核；elapsed 4873.3s 为实际壁钟（无休眠中断），运行期间无并发 GPU 任务。

## 七、结论与下一步

- **Stage1 结论：完成、硬约束全过；Q2-A 通过 0/87 有效候选（0/106）；无方向达到 Stage1 通过线；Top-K=10 已按预注册确定性规则选出供 Stage2 held-out 确认；不 promote、不扩 106（draft/injectable_directions=0）。**
- 下一步：按 §四.3 启动 Stage2（s60 n=60；23 条件 = 10 候选 + 10 反向 c=−0.31 + 3 随机；baseline 60；同参数/硬约束/停损 v4；prereg v4），分析用 `analyze_measure_v2.py --tag measure_v2_vllm106_stage2 --same-sign-ratio 0.6666667`；随后分级、报告、锚点/manifest/acceptance、公开契约校验与 GN-004 终审。
