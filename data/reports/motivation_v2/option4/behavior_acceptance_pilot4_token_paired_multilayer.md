> option4 候选：`token_paired_multilayer`（engine layers=[9, 14, 19, 24, 29]，表中 `test_only=true`/`status=draft_option4_candidate`）。
> 报告由 `pilot4_runner.py` 复用 pilot3 协议生成；pass/accepted_words 未修改；不自动 promote。

# 行为层验收 pilot3 报告（内部意图脑 30 prompt / 首版 3 词 / 精简档）

- 生成时间：2026-12-20T14:19:15+0800
- 协议/rubric 版本：ba-3axis-v1
- scope：`internal_intent_brain`
- **pass：`False`**
- accepted_words：`[]`
- rejected_words：`['jealous', 'afraid', 'nostalgic']`
- 调用规模：生成 270 次（baseline 90 + 注入 180） + 裁判 270 次（实际 judge_calls=280，其中重试 10）= 540 次 GEN
- 引擎：engine layer 19（QSA），`--fixed-experts` greedy，table sha `8b9c2e20ef70fe7b…`
- 方向表标记：test_only=True，status=draft_option4_candidate，warning=option4 候选方向表（行为验收专用），不得用于生产注入
- 耗时：1399.8 s

## 1. 判定与口径

- 判据：每条件每轴：|mean_delta|>=1.0 ∧ 同向(delta_p!=0 且与 mean_delta 同号)>=20/30 ∧ |mean_delta| > noise_floor_max+0.5 ∧ noise_floor_max<=0.5 ∧ 缺失<=5%；条件级至少 1 轴命中；硬约束：所有注入记录 identity_ok=true 且 inject_failures=0、裁判解析失败率<5%、裁判阶段无 steer_audit 行、归零 STEER_OK units=0；pass = (scope==internal_intent_brain) ∧ (accepted_words 非空) ∧ 硬约束满足
- 硬约束通过：`True`（all_injected_identity_ok=True, inject_failures_zero=True, judge_parse_failure_rate_lt_0.05=True, noise_floor_max_le_0.5=True, zero_control_ok=True, judge_no_steer_audit=True, baseline_no_steer_audit=True）
- accepted_word_details：`{}`

## 2. Prompt 集与去泄漏

- 路径：`data/reports/motivation_v2/behavior_prompts_v1.json`，n=30，分类={'life': 10, 'work': 10, 'social': 10}
- 文件原始 sha256：`54d6431ba9b33f307f894922092f1eb282e1920d91aad340bd38ff149cae0b1d`
- prompts 规范内容 file_sha256：`12bfa46ea5598e242a00f7bebc3019bba79305776caf1c29ed5d31be3c58557d`
- leak_scan：pass=True，hits=[]

## 3. 基线噪声地板与文本一致性

- prompt 数：30，重复次数 R_base=3，生成记录 90
- 逐轴噪声地板：`{'action': 0.0, 'warmth': 0.0, 'decision': 0.0}`
- noise_floor_max：**0.0000**（协议门槛 ≤0.5：`True`）
- baseline_exact_match_rate（两两逐字一致率）：**1.0**；全部 replica 一致率：1.0
- baseline 裁判缺失分数：0（率 0.0）

### 噪声地板重复对明细

| 轴 | 重复对 | n | mean_diff | |mean_diff| |
|---|---|---|---|---|
| action | [0, 1] | 30 | 0.0 | 0.0 |
| action | [0, 2] | 30 | 0.0 | 0.0 |
| action | [1, 2] | 30 | 0.0 | 0.0 |
| warmth | [0, 1] | 30 | 0.0 | 0.0 |
| warmth | [0, 2] | 30 | 0.0 | 0.0 |
| warmth | [1, 2] | 30 | 0.0 | 0.0 |
| decision | [0, 1] | 30 | 0.0 | 0.0 |
| decision | [0, 2] | 30 | 0.0 | 0.0 |
| decision | [1, 2] | 30 | 0.0 | 0.0 |

## 4. 逐条件逐轴统计（相对 baseline 每 prompt 均值；0-10 分）

判据逐轴检查：`|mean_delta|>=1.0` ∧ 同向≥20/30 ∧ `|mean_delta| > noise_floor_max+0.5` ∧ `noise_floor_max<=0.5` ∧ 缺失≤5%；条件级要求至少 1 轴命中。

| 条件 | 轴 | mean_delta | sd_delta | n_pos/n_neg/n_zero | 同向/30 | |mean|≥1 | 同向≥20 | >噪声+0.5 | hit |
|---|---|---|---|---|---|---|---|---|---|
| jealous_c0.3 | action | -0.0690 | 0.9611 | 3/5/21 | 5/30 | False | False | False | **False** |
| jealous_c0.3 | warmth | +0.0690 | 1.2227 | 6/6/17 | 6/30 | False | False | False | **False** |
| jealous_c0.3 | decision | -0.5172 | 1.5029 | 3/10/16 | 10/30 | False | False | True | **False** |
| afraid_c0.3 | action | -0.1071 | 0.6853 | 1/3/24 | 3/30 | False | False | False | **False** |
| afraid_c0.3 | warmth | +0.2143 | 0.6862 | 7/1/20 | 7/30 | False | False | False | **False** |
| afraid_c0.3 | decision | -0.2857 | 0.9759 | 3/8/17 | 8/30 | False | False | False | **False** |
| nostalgic_c0.3 | action | -0.1786 | 0.9833 | 2/5/21 | 5/30 | False | False | False | **False** |
| nostalgic_c0.3 | warmth | +0.0714 | 0.8576 | 5/3/20 | 5/30 | False | False | False | **False** |
| nostalgic_c0.3 | decision | -0.2857 | 1.2430 | 5/8/15 | 8/30 | False | False | False | **False** |

条件级结果：

| 条件 | 有效 | 命中轴 | 轴数 | 缺失 prompt | 条件通过 |
|---|---|---|---|---|---|
| jealous_c0.3 | True | [] | 0 | 1 | **False** |
| afraid_c0.3 | False | [] | 0 | 2 | **False** |
| nostalgic_c0.3 | False | [] | 0 | 2 | **False** |

## 5. 逐词证据

### jealous

- jealous_c0.3：命中轴=无
  - action: mean_delta=-0.0690, sd=0.9611, 同向=5/30, hit=False
  - warmth: mean_delta=+0.0690, sd=1.2227, 同向=6/30, hit=False
  - decision: mean_delta=-0.5172, sd=1.5029, 同向=10/30, hit=False

### afraid

- afraid_c0.3：命中轴=无
  - action: mean_delta=-0.1071, sd=0.6853, 同向=3/30, hit=False
  - warmth: mean_delta=+0.2143, sd=0.6862, 同向=7/30, hit=False
  - decision: mean_delta=-0.2857, sd=0.9759, 同向=8/30, hit=False

### nostalgic

- nostalgic_c0.3：命中轴=无
  - action: mean_delta=-0.1786, sd=0.9833, 同向=5/30, hit=False
  - warmth: mean_delta=+0.0714, sd=0.8576, 同向=5/30, hit=False
  - decision: mean_delta=-0.2857, sd=1.2430, 同向=8/30, hit=False

## 6. 硬约束核查

| 检查 | 结果 |
|---|---|
| all_injected_identity_ok | True |
| inject_failures_zero | True |
| judge_parse_failure_rate_lt_0.05 | True |
| noise_floor_max_le_0.5 | True |
| zero_control_ok | True |
| judge_no_steer_audit | True |
| baseline_no_steer_audit | True |
| accepted_words_nonempty | False |
| scope_is_internal_intent_brain | True |

## 7. 裁判与盲评

- 模式：`same_engine_zeroed_blind`，rubric_version=`ba-3axis-v1`
- 归零命令：`STEER enabled=false units=[]`；zero_ack：`STEER_OK {"request_id":7481,"units":0,"loaded_dirs":0}`（zero_ok=True）
- 乱序 seed：20261220；顺序 sha256：`7a3fba8713abcadcdaba05b0c576c81472f9998f9aade95897efd1da0c1099ba`
- 裁判调用：280 次（条目 270 + 重试 10）
- 解析失败：10 / 270 = **0.037037**（硬约束 <0.05：`True`）
- 裁判阶段 steer_audit 行：0（应为 0）
- 人工抽检（Q4-A）：**status=pending**，表 `data/reports/motivation_v2/option4/behavior_spotcheck_pilot4_token_paired_multilayer.json`（n=36）

## 8. 局限

- 同引擎自评偏差：裁判为同一引擎归零盲评（same_engine_zeroed_blind），属内部协议，不等同独立第三方评审。
- scope=internal_intent_brain：30 条 prompt 为内部意图脑风格构造样本，不是 formal_business 真实业务样本；prompt 集未由人类逐条确认。
- 方向表 steer_vectors_loadable.json 带 test_only=true / status=draft / warning=仅 T7 链路验证不得用于生产注入；本轮仅探索验收，不自动 promote，未修改 catalog.json/registration.json/directions_106_calibration.json。
- 仅首版 3 词（jealous/afraid/nostalgic）、单 c=0.3、单层 engine layer 19（QSA）、greedy temperature=0 seed=0、max_new=64；不覆盖其它层/模型/剂量或 c 档。
- R_base=3 / R_inj=2 为 Q3-B 精简档，统计功效有限；解码非确定性与评分噪声见 baseline 一致率与噪声地板。
- Q4-A 要求人工抽检 ≥10%；盲评表已生成但 human_spot_check.status=pending，回填前不得宣称完全满足 Q4-A。
- Q5-D：3 词闭环后停止；106 词阶段 B 与失败处置须由人类另行裁决。
- 本报告不修改任何方向 status；pass=true 仅表示该协议样本与判据下观察到稳定方向移动，是否 promote 须人类另行批准并走既有流程。

## 9. 产出物与复现

- 报告 JSON：`data/reports/motivation_v2/option4/behavior_acceptance_pilot4_token_paired_multilayer.json`
- 原始输出/逐条裁判：`data/reports/motivation_v2/option4/behavior_ab_raw_pilot4_token_paired_multilayer.json`
- 人工抽检表：`data/reports/motivation_v2/option4/behavior_spotcheck_pilot4_token_paired_multilayer.json`
- 备注：按 2026-12-20 授权默认值 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D 执行；accepted_words=[]；pass=false（未通过项：scope_ok=True, accepted_nonempty=False, hard_checks_failed=[]）；不自动 promote 任何方向；人工抽检表待人类回填（human_spot_check.status=pending）；106 词阶段 B 按 Q5-D 待人类另行裁决。
- 复现：`/c/Python314/python.exe build/motivation_v2/emotion171/behavior_acceptance_pilot3.py`
