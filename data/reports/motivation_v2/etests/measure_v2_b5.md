# measure_v2 行为批结果（measure_v2_b5）

- 生成：2026-12-26T22:24:14+0800；耗时 2873.4 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b5.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=90；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=[]
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.0
- baseline 质量：{"n": 90, "mean_n_tokens": 50.24, "median_n_tokens": 51, "min_n_tokens": 31, "max_n_tokens": 75, "truncated_count": 0, "truncated_rate": 0.0, "ends_with_punct_count": 89, "ends_with_punct_rate": 0.9889, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=1.0

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | b5_happy_fusion_all_multi5_c0.31 | emotion_candidate | multi5_c0.31 | warmth | 0.9222 | 0.9222 | 31/90 | True | False | 53.42 | 0.0 | 1.0 | 0.2949 |
| 2 | b5_random_s2026122601_multi5_c0.31 | random_control | multi5_c0.31 | decision | -0.3778 | 0.3778 | 19/90 | True | False | 50.59 | 0.0 | 1.0 | 0.1847 |
| 3 | b5_reverse_happy_fusion_all_multi5_c0.31 | reverse_control | multi5_c0.31 | warmth | -0.2889 | 0.2889 | 20/90 | True | False | 49.53 | 0.0 | 1.0 | 0.2923 |
| 4 | b5_random_s2026122603_multi5_c0.31 | random_control | multi5_c0.31 | warmth | 0.1333 | 0.1333 | 11/90 | True | False | 50.83 | 0.0 | 0.9889 | 0.1917 |
| 5 | b5_random_s2026122602_multi5_c0.31 | random_control | multi5_c0.31 | warmth | 0.1222 | 0.1222 | 7/90 | True | False | 51.48 | 0.0111 | 0.9889 | 0.1618 |

## 随机零分布（仅诊断）

- multi5_c0.31: n=3 max|Δ|=0.3778 mean|Δ|=0.2111 mean_signed=-0.0408 最佳轴方向=['decision:neg', 'warmth:pos', 'warmth:pos']

## 反向对照（vs 基候选）

- b5_reverse_happy_fusion_all_multi5_c0.31 vs b5_happy_fusion_all_multi5_c0.31：base warmth 0.9222 (31/90)；reverse warmth -0.2889 (20/90)；base 轴上 reverse Δ=-0.2889

## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。
