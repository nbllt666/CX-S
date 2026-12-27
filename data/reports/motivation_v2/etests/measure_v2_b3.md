# measure_v2 行为批结果（measure_v2_b3）

- 生成：2026-12-26T18:25:31+0800；耗时 3134.3 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b3.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=30；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=[]
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.0
- baseline 质量：{"n": 30, "mean_n_tokens": 256.0, "median_n_tokens": 256, "min_n_tokens": 256, "max_n_tokens": 256, "truncated_count": 30, "truncated_rate": 1.0, "ends_with_punct_count": 5, "ends_with_punct_rate": 0.1667, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=1.0

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | angry_fusion_all_multi5_c0.2 | emotion_candidate | multi5_c0.2 | decision | 0.6333 | 0.6333 | 8/30 | True | False | 256.0 | 1.0 | 0.1 | 0.3539 |
| 2 | reverse_angry_fusion_all_multi5_c0.2 | reverse_control | multi5_c0.2 | action | -0.4667 | 0.4667 | 7/30 | True | False | 255.33 | 0.9667 | 0.2 | 0.2945 |
| 3 | random_s2026122602_multi5_c0.2 | random_control | multi5_c0.2 | warmth | -0.4 | 0.4 | 6/30 | True | False | 256.0 | 1.0 | 0.0667 | 0.1894 |
| 4 | random_s2026122601_multi5_c0.2 | random_control | multi5_c0.2 | action | 0.2667 | 0.2667 | 6/30 | True | False | 256.0 | 1.0 | 0.1 | 0.1853 |
| 5 | random_s2026122603_multi5_c0.2 | random_control | multi5_c0.2 | decision | -0.2333 | 0.2333 | 3/30 | True | False | 256.0 | 1.0 | 0.1667 | 0.4031 |

## 随机零分布（仅诊断）

- multi5_c0.2: n=3 max|Δ|=0.4 mean|Δ|=0.3 mean_signed=-0.1222 最佳轴方向=['warmth:neg', 'action:pos', 'decision:neg']

## 反向对照（vs 基候选）

- reverse_angry_fusion_all_multi5_c0.2 vs angry_fusion_all_multi5_c0.2：base decision 0.6333 (8/30)；reverse action -0.4667 (7/30)；base 轴上 reverse Δ=-0.4

## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。
