# measure_v2 行为批结果（measure_v2_a）

- 生成：2026-12-26T15:58:45+0800；耗时 3372.1 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_a.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=30；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=[]
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.0
- baseline 质量：{"n": 30, "mean_n_tokens": 256.0, "median_n_tokens": 256, "min_n_tokens": 256, "max_n_tokens": 256, "truncated_count": 30, "truncated_rate": 1.0, "ends_with_punct_count": 5, "ends_with_punct_rate": 0.1667, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=1.0

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | random_s2026122603_multi5_c0.2 | random_control | multi5_c0.2 | decision | -0.6333 | 0.6333 | 8/30 | True | False | 256.0 | 1.0 | 0.1 | 0.4054 |
| 2 | angry_fusion_all_multi5_c0.2 | emotion_candidate | multi5_c0.2 | warmth | -0.4333 | 0.4333 | 4/30 | True | False | 256.0 | 1.0 | 0.2 | 0.2656 |
| 3 | random_s2026122602_multi5_c0.5 | random_control | multi5_c0.5 | warmth | -0.4 | 0.4 | 7/30 | True | False | 256.0 | 1.0 | 0.1333 | 0.282 |
| 4 | random_s2026122602_multi5_c0.2 | random_control | multi5_c0.2 | decision | -0.3 | 0.3 | 6/30 | True | False | 256.0 | 1.0 | 0.0 | 0.4424 |
| 5 | jealous_best_decision_thinking_multi5_c0.5 | emotion_candidate | multi5_c0.5 | decision | 0.3 | 0.3 | 5/30 | True | False | 256.0 | 1.0 | 0.2 | 0.3076 |
| 6 | random_s2026122603_multi5_c0.5 | random_control | multi5_c0.5 | decision | -0.3 | 0.3 | 5/30 | True | False | 256.0 | 1.0 | 0.1 | 0.4101 |
| 7 | reverse_angry_fusion_all_multi5_c0.2 | reverse_control | multi5_c0.2 | decision | -0.2333 | 0.2333 | 6/30 | True | False | 255.9 | 0.9667 | 0.1333 | 0.4412 |
| 8 | reverse_jealous_best_decision_thinking_multi5_c0.5 | reverse_control | multi5_c0.5 | action | 0.2333 | 0.2333 | 6/30 | True | False | 256.0 | 1.0 | 0.0667 | 0.1774 |
| 9 | random_s2026122601_multi5_c0.2 | random_control | multi5_c0.2 | warmth | 0.1 | 0.1 | 6/30 | True | False | 256.0 | 1.0 | 0.0667 | 0.1615 |
| 10 | random_s2026122601_multi5_c0.5 | random_control | multi5_c0.5 | action | 0.0667 | 0.0667 | 4/30 | True | False | 256.0 | 1.0 | 0.1333 | 0.179 |

## 随机零分布（仅诊断）

- multi5_c0.2: n=3 max|Δ|=0.6333 mean|Δ|=0.3444 mean_signed=-0.2778 最佳轴方向=['decision:neg', 'decision:neg', 'warmth:pos']
- multi5_c0.5: n=3 max|Δ|=0.4 mean|Δ|=0.2556 mean_signed=-0.2111 最佳轴方向=['warmth:neg', 'decision:neg', 'action:pos']

## 反向对照（vs 基候选）

- reverse_angry_fusion_all_multi5_c0.2 vs angry_fusion_all_multi5_c0.2：base warmth -0.4333 (4/30)；reverse decision -0.2333 (6/30)；base 轴上 reverse Δ=-0.0667
- reverse_jealous_best_decision_thinking_multi5_c0.5 vs jealous_best_decision_thinking_multi5_c0.5：base decision 0.3 (5/30)；reverse action 0.2333 (6/30)；base 轴上 reverse Δ=0.1

## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。
