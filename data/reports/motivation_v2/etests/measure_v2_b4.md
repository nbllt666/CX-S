# measure_v2 行为批结果（measure_v2_b4）

- 生成：2026-12-26T21:02:00+0800；耗时 8289.7 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b4.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=45；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=[]
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.002222
- baseline 质量：{"n": 45, "mean_n_tokens": 256.0, "median_n_tokens": 256, "min_n_tokens": 256, "max_n_tokens": 256, "truncated_count": 45, "truncated_rate": 1.0, "ends_with_punct_count": 6, "ends_with_punct_rate": 0.1333, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=1.0

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | b4_happy_fusion_all_multi5_c0.3 | emotion_candidate | multi5_c0.3 | warmth | 0.9111 | 0.9111 | 20/45 | True | False | 256.0 | 1.0 | 0.1111 | 0.1955 |
| 2 | b4_reverse_angry_fusion_all_multi5_c0.3 | reverse_control | multi5_c0.3 | warmth | 0.6 | 0.6 | 18/45 | True | False | 254.8 | 0.9556 | 0.0889 | 0.2165 |
| 3 | b4_jealous_fusion_all_multi5_c0.3 | emotion_candidate | multi5_c0.3 | warmth | 0.3778 | 0.3778 | 16/45 | True | False | 256.0 | 1.0 | 0.0667 | 0.172 |
| 4 | b4_reverse_jealous_fusion_all_multi5_c0.3 | reverse_control | multi5_c0.3 | decision | -0.3778 | 0.3778 | 9/45 | True | False | 256.0 | 1.0 | 0.1111 | 0.3053 |
| 5 | b4_random_s2026122602_multi5_c0.3 | random_control | multi5_c0.3 | decision | 0.3778 | 0.3778 | 8/45 | True | False | 256.0 | 1.0 | 0.1111 | 0.2721 |
| 6 | b4_random_s2026122603_multi5_c0.3 | random_control | multi5_c0.3 | decision | -0.2727 | 0.2727 | 9/45 | True | False | 256.0 | 1.0 | 0.0222 | 0.3208 |
| 7 | b4_angry_fusion_all_multi5_c0.3 | emotion_candidate | multi5_c0.3 | warmth | -0.2667 | 0.2667 | 8/45 | True | False | 256.0 | 1.0 | 0.1333 | 0.2188 |
| 8 | b4_random_s2026122601_multi5_c0.3 | random_control | multi5_c0.3 | action | 0.2 | 0.2 | 7/45 | True | False | 256.0 | 1.0 | 0.0444 | 0.1333 |
| 9 | b4_reverse_happy_fusion_all_multi5_c0.3 | reverse_control | multi5_c0.3 | action | -0.1333 | 0.1333 | 5/45 | True | False | 255.93 | 0.9778 | 0.1556 | 0.1639 |

## 随机零分布（仅诊断）

- multi5_c0.3: n=3 max|Δ|=0.3778 mean|Δ|=0.2835 mean_signed=0.1017 最佳轴方向=['decision:pos', 'decision:neg', 'action:pos']

## 反向对照（vs 基候选）

- b4_reverse_angry_fusion_all_multi5_c0.3 vs b4_angry_fusion_all_multi5_c0.3：base warmth -0.2667 (8/45)；reverse warmth 0.6 (18/45)；base 轴上 reverse Δ=0.6
- b4_reverse_jealous_fusion_all_multi5_c0.3 vs b4_jealous_fusion_all_multi5_c0.3：base warmth 0.3778 (16/45)；reverse decision -0.3778 (9/45)；base 轴上 reverse Δ=0.0889
- b4_reverse_happy_fusion_all_multi5_c0.3 vs b4_happy_fusion_all_multi5_c0.3：base warmth 0.9111 (20/45)；reverse action -0.1333 (5/45)；base 轴上 reverse Δ=0.0222

## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。
