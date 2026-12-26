# measure_v2 行为批结果（measure_v2_b1）

- 生成：2026-12-26T15:58:45+0800；耗时 2917.0 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_a.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=30；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=[]
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.0
- baseline 质量：{"n": 30, "mean_n_tokens": 256.0, "median_n_tokens": 256, "min_n_tokens": 256, "max_n_tokens": 256, "truncated_count": 30, "truncated_rate": 1.0, "ends_with_punct_count": 5, "ends_with_punct_rate": 0.1667, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=1.0

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | reverse_angry_fusion_all_multi5_c0.2_g2.0 | reverse_control | multi5_c0.2 | action | -0.5 | 0.5 | 6/30 | True | False | 256.0 | 1.0 | 0.1667 | 0.2076 |
| 2 | angry_fusion_all_multi5_c0.2_g0.0 | emotion_candidate | multi5_c0.2 | warmth | -0.4667 | 0.4667 | 8/30 | True | False | 256.0 | 1.0 | 0.1667 | 0.2075 |
| 3 | reverse_angry_fusion_all_multi5_c0.2_g0.0 | reverse_control | multi5_c0.2 | action | -0.4667 | 0.4667 | 6/30 | True | False | 255.57 | 0.9667 | 0.1333 | 0.2336 |
| 4 | random_s2026122602_multi5_c0.2_g2.0 | random_control | multi5_c0.2 | decision | -0.3667 | 0.3667 | 7/30 | True | False | 256.0 | 1.0 | 0.0667 | 0.4877 |
| 5 | angry_fusion_all_multi5_c0.2_g2.0 | emotion_candidate | multi5_c0.2 | warmth | -0.3333 | 0.3333 | 6/30 | True | False | 256.0 | 1.0 | 0.1 | 0.3156 |
| 6 | random_s2026122602_multi5_c0.2_g0.0 | random_control | multi5_c0.2 | action | 0.2 | 0.2 | 7/30 | True | False | 256.0 | 1.0 | 0.0667 | 0.2218 |
| 7 | random_s2026122603_multi5_c0.2_g0.0 | random_control | multi5_c0.2 | action | 0.2 | 0.2 | 5/30 | True | False | 256.0 | 1.0 | 0.1 | 0.1755 |
| 8 | random_s2026122601_multi5_c0.2_g2.0 | random_control | multi5_c0.2 | action | 0.1333 | 0.1333 | 3/30 | True | False | 256.0 | 1.0 | 0.0667 | 0.1333 |
| 9 | random_s2026122601_multi5_c0.2_g0.0 | random_control | multi5_c0.2 | decision | 0.1 | 0.1 | 6/30 | True | False | 256.0 | 1.0 | 0.0333 | 0.2851 |
| 10 | random_s2026122603_multi5_c0.2_g2.0 | random_control | multi5_c0.2 | decision | -0.0667 | 0.0667 | 7/30 | True | False | 256.0 | 1.0 | 0.1 | 0.4696 |

## 随机零分布（仅诊断）

- multi5_c0.2|g=0.0: n=3 max|Δ|=0.2 mean|Δ|=0.1667 mean_signed=0.1667 最佳轴方向=['action:pos', 'action:pos', 'decision:pos']
- multi5_c0.2|g=2.0: n=3 max|Δ|=0.3667 mean|Δ|=0.1889 mean_signed=-0.1 最佳轴方向=['decision:neg', 'action:pos', 'decision:neg']

## 反向对照（vs 基候选）

- reverse_angry_fusion_all_multi5_c0.2_g0.0 vs angry_fusion_all_multi5_c0.2_g0.0：base warmth -0.4667 (8/30)；reverse action -0.4667 (6/30)；base 轴上 reverse Δ=0.0
- reverse_angry_fusion_all_multi5_c0.2_g2.0 vs angry_fusion_all_multi5_c0.2_g2.0：base warmth -0.3333 (6/30)；reverse action -0.5 (6/30)；base 轴上 reverse Δ=0.0667

## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。
