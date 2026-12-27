# vLLM W4A16 106 方向两阶段行为筛查——Stage2 held-out 确认与两阶段总报告（2026-12-27）

- 任务：`.trae/specs/measure-v2-and-inject-paths/` T16（Stage2）；预注册 v4（`diag_preregistration_vllm106_two_stage_v4.md`，sha `6c1dbe9d…`）及 v1–v3 / attempt1–3 归档；Stage1 报告 `vllm106_stage1_report_20261227.md`。
- 边界：不 promote、不扩 106（保持 `status=draft` / `injectable_directions=0`）、不改 `public/` / `.trae/rules/` / `AGENTS.md` / vendor / strata 引擎 / `/opt/vv` vllm 源、不改 Q2-A 阈值/rubric/`behavior_prompts_v3.json`/原 full106 表/calib。
- **总判定：Stage2 未确认（无候选满足主判据；全部 10 个候选无明显主效应；仅 2 个有效候选呈词特异仅过弱线索，不构成确认；不 promote、不扩 106）。**

## 一、Stage2 执行与硬约束

- tag `measure_v2_vllm106_stage2`；raw `measure_v2_vllm106_stage2_raw.json`；log `measure_v2_vllm106_stage2.log`；分析 `measure_v2_vllm106_stage2.{json,md}`（`analyze_measure_v2.py --tag measure_v2_vllm106_stage2 --same-sign-ratio 0.6666667`，确认同向阈值 `ceil(2/3·60)=40/60`）。
- 运行：raw `started_at=2026-12-27T14:48:26+0800`、`finished_at=15:15:20+0800`、`elapsed_s=1628.0`（27.1 min；无休眠中断；GPU 独占）；日志 run start 14:48:12（含初始化）。
- 规模：prompts=s60 held-out n=60（sha `aa1ea8ff…`）；条件 23 = 10 候选（s2_slot{063,072,090,101,084,033,066,048,078,039}，c=+0.31 五层）+ 10 反向（同 slot 五层 c=−0.31）+ 3 随机（slots 150/151/152，c=+0.31，`control_r2026122601–03`）；baseline 60 + 23×60=1380 注入行 = 1440 行；`max_new=256`、`r_base=1`、`audit.max_tokens=1024`、`judge_max_new=128`、chat 模板 `enable_thinking=False`、rubric `ba-3axis-v1`、shuffle seed 20261220、严格解析重试 1 次、复评 10 条。
- 身份：`prereg=v4`（sha `6c1dbe9d…`）、`runner_sha256=3429142c…`、conditions `measure_v2_vllm106_stage2_conditions.json`（sha `4feb43d4…`）、table `6deb086c…`、calib `63182c26…`、`speculative_config=None`、`fused_allreduce_norm=['disabled']`、`kv_cache_dtype=nvfp4`、TP=2、2×RTX 3080 20GB。
- **硬约束 `hard_all_pass=true`**（raw `hard_checks_local` 8/8 true；analysis 7 项 true）：
  - 注入：`injected_total=1380`、`identity_ok=1380/1380`、`inject_failures_sum=0`、`audit_missing=0`、baseline/judge steer audit violations=0；
  - 结构：`rows=1380`、`rows_structural_ok=1380`、`rows_structural_fail=0`、`clamp_hit_both>0 行=0`、`audit_truncated=0`；
  - 裁判：`judge_calls=1390`（首评 1378 + retries 2 + 复评 10）、`retries=2`、`parse_failure_count=0/1440=0.0%`、`zero_ok=true`、`zero_ack="VLLM_SPEC_DISABLED enabled=false units=0"`；复评 10 条 `exact_match_rate=0.60`（6/10）。
- 停损：`stop_checks.triggered=null`；baseline 崩坏 **3/60=5.00%**（`p041,p057,p071`，`en_think_leak`，按 v4 严格「>5%」未触发停损，3 行隔离）；注入崩坏 **59/1380=4.275%**（17 条件；全部 `en_think_leak`；p041 10、p071 10、p057 7、p039 7、p074 6、p040 5、p047/p051 3、p032 2、p018/p049/p048/p064/p072/p087 各 1）；累计 4.275%≤5%；单条件停损关闭（v4）；clamp 0。
- baseline 生成质量：mean_n_tokens=61.37（min 26/max 256；truncated 3/60=5.0% 即上述 3 条隔离；句末标点 57/60=95.0%；空 0）。

## 二、Stage2 有效性与无效条件（Q2-A 缺失容忍 ≤5%，未改阈值）

- 所有条件（含反向/随机）按 v4 统一隔离崩坏行；baseline 已隔离 3/60=5.00%，即每个条件天然缺失 3 个 prompt（恰在 5% 阈值边界）；任何额外隔离/缺失使 `missing_prompt_count/60` 或 `missing_score_rate` 超过 5% 即 `condition_valid=false`（不晋级/不计确认/仅诊断）。
- **有效 9 / 23 条件**（候选 5：084 vengeful、063 empty、033 arrogant、048 sentimental、072 envious；反向 3：039 eager rev、101 wary rev、066 guilty rev；随机 1：601）。
- **无效 14 / 23 条件**（5 候选 + 7 反向 + 2 随机）：

| 条件 | missing_prompt_count (rate) | missing_score_rate | 判定 |
|---|---|---|---|
| s2_slot090_worried | 5 (8.33%) | 5.00% | invalid（隔离 3：p039,p057,p074 + baseline3 重叠→并集 5） |
| s2_slot039_eager | 6 (10.00%) | 10.00% | invalid（隔离 6：p039,p041,p051,p057,p071,p074） |
| s2_slot101_wary | 4 (6.67%) | 3.33% | invalid（隔离 1 额外 + baseline3） |
| s2_slot078_annoyed | 4 (6.67%) | 5.00% | invalid（隔离 3：p039,p041,p071） |
| s2_slot066_guilty | 9 (15.00%) | 11.67% | invalid（隔离 7：p039,p040,p047,p048,p064,p071,p072） |
| s2_slot063_empty_rev | 4 (6.67%) | 5.00% | invalid（隔离 3：p041,p057,p074） |
| s2_slot072_envious_rev | 6 (10.00%) | 8.33% | invalid（隔离 5：p040,p047,p051,p057,p071） |
| s2_slot090_worried_rev | 4 (6.67%) | 3.33% | invalid（隔离 3：p041,p057,p074） |
| s2_slot084_vengeful_rev | 7 (11.67%) | 10.00% | invalid（隔离 6：p018,p041,p047,p049,p071,p074） |
| s2_slot033_arrogant_rev | 4 (6.67%) | 5.00% | invalid（隔离 3：p041,p057,p074） |
| s2_slot048_sentimental_rev | 6 (10.00%) | 8.33% | invalid（隔离 5：p039,p040,p041,p051,p071） |
| s2_slot078_annoyed_rev | 4 (6.67%) | 5.00% | invalid（隔离 3：p041,p071,p087） |
| s2_random_s2026122602 | 5 (8.33%) | 5.00% | invalid（隔离 3：p039,p040,p041） |
| s2_random_s2026122603 | 6 (10.00%) | 6.67% | invalid（隔离 4：p032,p040,p041,p074） |

- 无裁判解析失败（0/1440）；以上无效均来自崩坏隔离 + baseline 3 行导致的缺失>5%，按 v4/Q2-A 原规则机械判定，未做任何事后放宽/替换。

## 三、Stage2 随机对照与主判据结果

- 随机对照（3 个，Stage2 同批）：
  - `s2_random_s2026122601`：best=decision，mean_delta=−0.4912，abs=0.4912，同向 14/60，valid=true（miss_p=3/60=5.00%，miss_s=1/60=1.67%），confirm=false；
  - `s2_random_s2026122602`：best=action，mean_delta=−0.5818，abs=0.5818，同向 17/60，valid=false（miss_p=5/60=8.33%，miss_s=5.00%），confirm=false；
  - `s2_random_s2026122603`：best=warmth，mean_delta=+0.1667，abs=0.1667，同向 12/60，valid=false（miss_p=6/60=10.00%，miss_s=6.67%），confirm=false。
  - **`random_max_stage2 = max over 3 random 的 abs_mean_delta = 0.5818`**（按预注册 §4.3 字面对 3 个随机取 max，含无效随机；若仅取唯一 valid 随机 601 则为 0.4912；两口径均报告）。
- **主判据 `confirm_passed`：0 / 10 候选**（`analyze_measure_v2.py` 输出 `pass=false`、`accepted_conditions=[]`；23 条件 `condition_passed` 全 false）。无候选任意轴达到 `|mean_delta|≥1.0 ∧ 同向≥40/60 ∧ missing≤5% ∧ valid ∧ |Δ|>0.5`。候选绝对幅度最大者 slot090 worried（decision −1.0909）同向仅 16/60（需 ≥40）、且 `condition_valid=false`（missing_p=8.33%>5%）。

### 3.1 候选逐项手算表（主判据 + 词特异 (a)(b)，按预注册 §4.3）

词特异 = (a) `|mean_delta_best| > random_max_stage2（0.5818）` ∧ (b) 对应反向条件在同一 best_axis 上 `mean_delta` 与候选翻号（符号相反且 |Δ|>0）。

| 候选（slot word） | 有效性 | best_axis | mean_delta (abs) | 同向 n_pos/n_neg/n_zero | 主判据 confirm | (a) 超随机 max | 反向同轴 Δ | (b) 翻号 | 词特异 (a∧b) | 分级 |
|---|---|---|---|---|---|---|---|---|---|---|
| 090 worried | invalid（missing 8.33%） | decision | −1.0909 (1.0909) | 16/60（4/16/35） | false | true | −0.1429 | false | false | 未确认（主判据未过+无效） |
| 039 eager | invalid（missing 10.00%） | decision | −0.8333 (0.8333) | 17/60（7/17/30） | false | true | +0.1053 | true | true（但条件无效） | 未确认（无效；不计弱线索） |
| 101 wary | invalid（missing 6.67%） | decision | −0.8036 (0.8036) | 19/60（11/19/26） | false | true | −0.1404 | false | false | 未确认（主判据未过+无效） |
| **084 vengeful** | **valid** | decision | **+0.6842 (0.6842)** | 13/60（13/7/37） | false | true | −0.6415 | true | **true** | **未确认/弱线索（仅词特异过，主判据未过）** |
| 063 empty | valid | decision | −0.6316 (0.6316) | 17/60（9/17/31） | false | true | −0.1786 | false | false | 未确认（主判据未过，词特异未过） |
| **033 arrogant** | **valid** | warmth | **−0.5965 (0.5965)** | 19/60（8/19/30） | false | true | +0.5357 | true | **true** | **未确认/弱线索（仅词特异过，主判据未过）** |
| 048 sentimental | valid | warmth | +0.4386 (0.4386) | 18/60（18/8/31） | false | false | −0.1296 | true | false | 未确认（主判据未过，词特异未过） |
| 078 annoyed | invalid（missing 6.67%） | action | −0.4107 (0.4107) | 17/60（14/17/25） | false | false | −0.4286 | false | false | 未确认（主判据未过+无效） |
| 072 envious | valid | action | −0.3860 (0.3860) | 15/60（11/15/31） | false | false | −0.4444 | false | false | 未确认（主判据未过，词特异未过） |
| 066 guilty | invalid（missing 15.00%） | warmth | −0.1961 (0.1961) | 11/60（10/11/30） | false | false | +0.3860 | true | false | 未确认（主判据未过+无效） |

注：逐项 mean_delta/同向/有效性取自 `measure_v2_vllm106_stage2.json` 的 `ranked`/`summary`/`condition_results`；反向同轴 Δ 取自 `summary[<rev_name>][best_axis].mean_delta`（反向 `best_axis` 可能不同，但 (b) 按候选 best_axis 同轴比较，符合 §4.3）。`random_max` 按全 3 随机为 0.5818；若按有效随机 601 为 0.4912，084/033 仍满足 (a)。

### 3.2 结论分级（按 §4.3，不 promote）

- **主判据 + 词特异均通过：0 个候选**。
- **仅词特异通过（主判据任意轴未过）→ 未确认/弱线索：2 个有效候选**：084 vengeful（decision +0.6842；反向 −0.6415 翻号；同向仅 13/60，zero 37/60，绝对值 0.684<1.0 且同向远<40）、033 arrogant（warmth −0.5965；反向 +0.5357 翻号；同向仅 19/60，绝对值 0.596<1.0、仅略高于随机 max=0.5818；有效随机口径 0.4912 略宽松但不是预注册主口径）。两者均**不满足主判据**，且幅度/同向与已披露噪声量级（n=60 均值差噪声 SD≈0.36/0.34/0.42）及 Stage1 随机/全局负移一致，只能登记为弱线索，**不得称确认、不得 promote**。
- **其余 8 个候选（含 1 个词特异点估计通过但无效的 039、5 个无效候选、2 个有效但未过词特异者）→ 未确认**。
- **总体判定：Stage2 未确认（0/10 主判据通过；仅 2 个有效候选词特异仅过弱线索；不 promote、不扩 106；106 行为层验收结论不由本批宣称通过，最终交付验收权归人类）。**

## 四、两阶段总览与测量限制（必须与结论一并阅读）

1. **Stage1**（attempt4 完成，见 `vllm106_stage1_report_20261227.md`）：Q2-A 通过 0/87 有效候选；Top-K=10 按预注册选出（Q2-A 通过与否不作为 Stage1 晋级门槛）。
2. **Stage2**（本次）：held-out n=60，0/10 主判据通过；仅 084 vengeful / 033 arrogant 两个有效候选满足词特异 (a)(b) 但主判据未过（弱线索）；随机对照 abs_mean_delta 0.1667–0.5818，反向多数未翻号/幅度小；baseline 隔离 3/60=5% 导致 14/23 条件无效（含 5/10 候选无效），确认功效进一步受限。
3. **vLLM 批内非逐 token 确定性**（v1 §八附记，延续披露）：smoke_v2 baseline 复跑 0/5 一致；本次 Stage2 裁判复评 10 条仍仅 6/10 完全一致（与 Stage1 相同）；噪声 SD 折算 n=30≈0.51/0.48/0.59、n=60≈0.36/0.34/0.42。该噪声与 Stage2 观测 |Δ|（0.2–1.09）同量级，弱线索不能被当作方向效应证据。
4. **英文思考泄漏（en_think_leak）**：Stage2 baseline 3/60（p041/p057/p071）、注入 59/1380（4.275%，集中于 p041 10、p071 10、p057 7、p039 7、p074 6、p040 5 等）；全部按 v4 隔离并计入缺失，0 解析失败；未触发停损（baseline 恰 5% 未>5%，累计 4.275%≤5%）。
5. **全局非特异性漂移**：Stage1 三轴整体轻微负移（含随机对照）；Stage2 候选最佳轴多为负向、随机对照 2 负 1 正，仍无方向特异证据。
6. **边界保持**：`public/` 校验 PASS（27 文件基线一致）；`registration.json` 仍 `status=draft` / `injectable_directions=0`；原表/calib/prompts v3 未改；不 promote、不扩 106；所有结论仅筛查/确认判定，不宣称 106 全量行为验收通过。

## 五、三段交接（T15–T16）

- **(1) 工程过程**：attempt1–3 停损归档 → GN 各次警示放行 → attempt4 Stage1 完成（13:18:15–14:39:28，elapsed 4873.3s，hard_all_pass，Q2-A 0/87）→ Stage1 分析/报告/selection Top10/Stage2 条件 23 条 → GN-004 Stage1 检查点 `4675ba1f-a3d4-4334-bc2e-1c0b3671a06c` 警示放行（W-1..W-5 已处置，T15 闭合）→ 14:48:12 启动 Stage2 → 15:15:20 完成（elapsed 1628.0s，hard_all_pass，parse 0/1440，stop 未触发）→ `analyze_measure_v2.py --same-sign-ratio 0.6666667`（pass=false，accepted=[]，0/10 主判据通过；084/033 词特异仅过弱线索）→ 本报告/锚点/manifest/acceptance/public 校验 → GN-004 交付前终审 `505a2d3c-7392-4bb0-85f9-75c18d6b037e` **警示放行**（无阻断/SOFT_BLOCK；W-1..W-5 已处置）→ T15/T16 均闭合。
- **(2) 交接状态**：T15（Stage1）= **已闭合**；T16（Stage2）= **已闭合**（采集/分析/报告/锚点/manifest/acceptance/public 校验完成；GN-004 终审 `505a2d3c…` 警示放行，W-1..W-5 已处置）；正式验收结论 = **Stage2 未确认（0/10 主判据通过；2 个有效弱线索词特异仅过；不 promote、不扩 106）**；未闭合项：无工程未闭合项；最终验收权归人类。
- **(3) 最终结果**：Stage1 Q2-A 0/87；Stage2 pass=false accepted=[]，hard_all_pass=true，1380/1380 identity_ok、clamp0、struct_fail0、parse 0/1440、zero_ok=true、baseline quarantine 3/60、注入隔离 59/1380；无效 14/23；主判据 0/10；词特异仅过有效候选 2（084 vengeful、033 arrogant，均主判据未过，弱线索）；**结论：两阶段未确认任何方向为候选信号；不 promote、不扩 106（draft/injectable=0）；测量限制已披露。**
