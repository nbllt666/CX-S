# measure_v2 行为批结果（measure_v2_b6）

- 生成：2026-12-27T09:37:49+0800；耗时 40287.5 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b6.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=90；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=['b6_happy_decision_mean_multi5_c0.31']
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.0
- baseline 质量：{"n": 90, "mean_n_tokens": 50.24, "median_n_tokens": 51, "min_n_tokens": 31, "max_n_tokens": 75, "truncated_count": 0, "truncated_rate": 0.0, "ends_with_punct_count": 89, "ends_with_punct_rate": 0.9889, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=1.0

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | b6_happy_decision_mean_multi5_c0.31 | diagnostic_probe | multi5_c0.31 | warmth | 1.0111 | 1.0111 | 34/90 | True | True | 53.44 | 0.0 | 1.0 | 0.2868 |
| 2 | b6_happy_fusion_orth_rp_multi5_c0.31 | diagnostic_probe | multi5_c0.31 | warmth | 0.6 | 0.6 | 24/90 | True | False | 59.5 | 0.0333 | 0.9778 | 0.2401 |
| 3 | b6_happy_rp_mean_multi5_c0.31 | diagnostic_probe | multi5_c0.31 | warmth | 0.5333 | 0.5333 | 26/90 | True | False | 53.32 | 0.0111 | 1.0 | 0.2863 |
| 4 | b6_reverse_happy_decision_mean_multi5_c0.31 | reverse_control | multi5_c0.31 | warmth | -0.5333 | 0.5333 | 18/90 | True | False | 48.73 | 0.0 | 1.0 | 0.2479 |
| 5 | b6_reverse_happy_fusion_orth_rp_multi5_c0.31 | reverse_control | multi5_c0.31 | warmth | -0.5 | 0.5 | 21/90 | True | False | 48.8 | 0.0 | 0.9889 | 0.2549 |
| 6 | b6_random_s2026122601_multi5_c0.31 | random_control | multi5_c0.31 | decision | -0.3778 | 0.3778 | 19/90 | True | False | 50.59 | 0.0 | 1.0 | 0.1847 |
| 7 | b6_reverse_happy_rp_mean_multi5_c0.31 | reverse_control | multi5_c0.31 | warmth | 0.1778 | 0.1778 | 13/90 | True | False | 50.73 | 0.0 | 1.0 | 0.2405 |
| 8 | b6_shared_rp_axis_multi5_c0.31 | diagnostic_probe | multi5_c0.31 | warmth | -0.1667 | 0.1667 | 20/90 | True | False | 53.31 | 0.0 | 1.0 | 0.3016 |
| 9 | b6_random_s2026122603_multi5_c0.31 | random_control | multi5_c0.31 | warmth | 0.1333 | 0.1333 | 11/90 | True | False | 50.83 | 0.0 | 0.9889 | 0.1917 |
| 10 | b6_random_s2026122602_multi5_c0.31 | random_control | multi5_c0.31 | warmth | 0.1222 | 0.1222 | 7/90 | True | False | 51.48 | 0.0111 | 0.9889 | 0.1618 |
| 11 | b6_reverse_shared_rp_axis_multi5_c0.31 | reverse_control | multi5_c0.31 | warmth | 0.0556 | 0.0556 | 14/90 | True | False | 49.89 | 0.0 | 1.0 | 0.2388 |

## 随机零分布（仅诊断）

- multi5_c0.31: n=3 max|Δ|=0.3778 mean|Δ|=0.2111 mean_signed=-0.0408 最佳轴方向=['decision:neg', 'warmth:pos', 'warmth:pos']

## 反向对照（vs 基候选）

- b6_reverse_shared_rp_axis_multi5_c0.31 vs b6_shared_rp_axis_multi5_c0.31：base warmth -0.1667 (20/90)；reverse warmth 0.0556 (14/90)；base 轴上 reverse Δ=0.0556
- b6_reverse_happy_rp_mean_multi5_c0.31 vs b6_happy_rp_mean_multi5_c0.31：base warmth 0.5333 (26/90)；reverse warmth 0.1778 (13/90)；base 轴上 reverse Δ=0.1778
- b6_reverse_happy_decision_mean_multi5_c0.31 vs b6_happy_decision_mean_multi5_c0.31：base warmth 1.0111 (34/90)；reverse warmth -0.5333 (18/90)；base 轴上 reverse Δ=-0.5333
- b6_reverse_happy_fusion_orth_rp_multi5_c0.31 vs b6_happy_fusion_orth_rp_multi5_c0.31：base warmth 0.6 (24/90)；reverse warmth -0.5 (21/90)；base 轴上 reverse Δ=-0.5

## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。

## 展示口径备注（GN-004 W-2/W-3）
- 上表 `passed` 列中的 `True` 来自旧 Q2-A 判据（同向≥20-of-30、不适用于 n=90/诊断批），**不代表确认**；本批顶层结果为 `pass=False`、`accepted_conditions=[]`。
- 复评一致性 compared=10 来自复用的 B5 baseline（B6 自身 `judge_repeat=0/0`）；`total_judged_rows=1080` = B6 990 + B5 baseline 90（B6 实际 `judge_calls=990`）。
