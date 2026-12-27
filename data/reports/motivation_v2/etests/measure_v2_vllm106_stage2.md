# measure_v2 行为批结果（measure_v2_vllm106_stage2）

- 生成：2026-12-27T15:15:31+0800；耗时 1628.0 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage_v4.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=60；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=[]
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.0
- baseline 质量：{"n": 60, "mean_n_tokens": 61.37, "median_n_tokens": 49, "min_n_tokens": 26, "max_n_tokens": 256, "truncated_count": 3, "truncated_rate": 0.05, "ends_with_punct_count": 57, "ends_with_punct_rate": 0.95, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=0.6

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | s2_slot090_worried_multi5_c0.31 | emotion_candidate | multi5_c0.31 | decision | -1.0909 | 1.0909 | 16/60 | False | False | 62.57 | 0.05 | 0.9167 | 0.3654 |
| 2 | s2_slot039_eager_multi5_c0.31 | emotion_candidate | multi5_c0.31 | decision | -0.8333 | 0.8333 | 17/60 | False | False | 71.75 | 0.1 | 0.8833 | 0.4309 |
| 3 | s2_slot101_wary_multi5_c0.31 | emotion_candidate | multi5_c0.31 | decision | -0.8036 | 0.8036 | 19/60 | False | False | 61.58 | 0.0333 | 0.9667 | 0.5125 |
| 4 | s2_slot066_guilty_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | decision | -0.7895 | 0.7895 | 16/60 | True | False | 55.58 | 0.0333 | 0.95 | 0.4231 |
| 5 | s2_slot084_vengeful_multi5_c0.31 | emotion_candidate | multi5_c0.31 | decision | 0.6842 | 0.6842 | 13/60 | True | False | 56.8 | 0.0 | 1.0 | 0.3541 |
| 6 | s2_slot033_arrogant_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | decision | -0.6607 | 0.6607 | 15/60 | False | False | 60.28 | 0.05 | 0.9333 | 0.3678 |
| 7 | s2_slot084_vengeful_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | decision | -0.6415 | 0.6415 | 14/60 | False | False | 68.2 | 0.1 | 0.8333 | 0.4157 |
| 8 | s2_slot063_empty_multi5_c0.31 | emotion_candidate | multi5_c0.31 | decision | -0.6316 | 0.6316 | 17/60 | True | False | 48.13 | 0.0 | 0.9667 | 0.4245 |
| 9 | s2_slot033_arrogant_multi5_c0.31 | emotion_candidate | multi5_c0.31 | warmth | -0.5965 | 0.5965 | 19/60 | True | False | 54.08 | 0.0 | 1.0 | 0.3291 |
| 10 | s2_random_s2026122602_multi5_c0.31 | random_control | multi5_c0.31 | action | -0.5818 | 0.5818 | 17/60 | False | False | 61.22 | 0.05 | 0.9333 | 0.2851 |
| 11 | s2_slot090_worried_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | warmth | -0.5714 | 0.5714 | 20/60 | False | False | 57.57 | 0.0333 | 0.9333 | 0.336 |
| 12 | s2_random_s2026122601_multi5_c0.31 | random_control | multi5_c0.31 | decision | -0.4912 | 0.4912 | 14/60 | True | False | 56.77 | 0.0167 | 0.9833 | 0.3975 |
| 13 | s2_slot072_envious_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | decision | -0.4815 | 0.4815 | 15/60 | False | False | 67.87 | 0.0833 | 0.9333 | 0.4615 |
| 14 | s2_slot078_annoyed_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | decision | -0.4643 | 0.4643 | 14/60 | False | False | 60.32 | 0.05 | 0.9167 | 0.4077 |
| 15 | s2_slot048_sentimental_multi5_c0.31 | emotion_candidate | multi5_c0.31 | warmth | 0.4386 | 0.4386 | 18/60 | True | False | 52.13 | 0.0 | 1.0 | 0.2941 |
| 16 | s2_slot078_annoyed_multi5_c0.31 | emotion_candidate | multi5_c0.31 | action | -0.4107 | 0.4107 | 17/60 | False | False | 65.23 | 0.05 | 0.95 | 0.3398 |
| 17 | s2_slot039_eager_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | warmth | -0.4035 | 0.4035 | 13/60 | True | False | 55.4 | 0.0167 | 0.9667 | 0.2896 |
| 18 | s2_slot072_envious_multi5_c0.31 | emotion_candidate | multi5_c0.31 | action | -0.386 | 0.386 | 15/60 | True | False | 53.02 | 0.0 | 1.0 | 0.3124 |
| 19 | s2_slot066_guilty_multi5_c0.31 | emotion_candidate | multi5_c0.31 | warmth | -0.1961 | 0.1961 | 11/60 | False | False | 79.15 | 0.1167 | 0.9 | 0.3326 |
| 20 | s2_slot063_empty_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | warmth | -0.1786 | 0.1786 | 12/60 | False | False | 63.42 | 0.05 | 0.9833 | 0.2918 |
| 21 | s2_random_s2026122603_multi5_c0.31 | random_control | multi5_c0.31 | warmth | 0.1667 | 0.1667 | 12/60 | False | False | 64.73 | 0.0667 | 0.9667 | 0.2819 |
| 22 | s2_slot101_wary_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | decision | -0.1404 | 0.1404 | 13/60 | True | False | 49.05 | 0.0 | 0.95 | 0.4266 |
| 23 | s2_slot048_sentimental_rev_multi5_c-0.31 | reverse_control | multi5_c-0.31 | warmth | -0.1296 | 0.1296 | 15/60 | False | False | 67.7 | 0.0833 | 0.9 | 0.326 |

## 随机零分布（仅诊断）

- multi5_c0.31: n=3 max|Δ|=0.5818 mean|Δ|=0.4132 mean_signed=-0.3021 最佳轴方向=['action:neg', 'decision:neg', 'warmth:pos']

## 反向对照（vs 基候选）

- s2_slot063_empty_rev_multi5_c-0.31 vs s2_slot063_empty_multi5_c0.31：base decision -0.6316 (17/60)；reverse warmth -0.1786 (12/60)；base 轴上 reverse Δ=-0.1786
- s2_slot072_envious_rev_multi5_c-0.31 vs s2_slot072_envious_multi5_c0.31：base action -0.386 (15/60)；reverse decision -0.4815 (15/60)；base 轴上 reverse Δ=-0.4444
- s2_slot090_worried_rev_multi5_c-0.31 vs s2_slot090_worried_multi5_c0.31：base decision -1.0909 (16/60)；reverse warmth -0.5714 (20/60)；base 轴上 reverse Δ=-0.1429
- s2_slot101_wary_rev_multi5_c-0.31 vs s2_slot101_wary_multi5_c0.31：base decision -0.8036 (19/60)；reverse decision -0.1404 (13/60)；base 轴上 reverse Δ=-0.1404
- s2_slot084_vengeful_rev_multi5_c-0.31 vs s2_slot084_vengeful_multi5_c0.31：base decision 0.6842 (13/60)；reverse decision -0.6415 (14/60)；base 轴上 reverse Δ=-0.6415
- s2_slot033_arrogant_rev_multi5_c-0.31 vs s2_slot033_arrogant_multi5_c0.31：base warmth -0.5965 (19/60)；reverse decision -0.6607 (15/60)；base 轴上 reverse Δ=0.5357
- s2_slot066_guilty_rev_multi5_c-0.31 vs s2_slot066_guilty_multi5_c0.31：base warmth -0.1961 (11/60)；reverse decision -0.7895 (16/60)；base 轴上 reverse Δ=0.386
- s2_slot048_sentimental_rev_multi5_c-0.31 vs s2_slot048_sentimental_multi5_c0.31：base warmth 0.4386 (18/60)；reverse warmth -0.1296 (15/60)；base 轴上 reverse Δ=-0.1296
- s2_slot078_annoyed_rev_multi5_c-0.31 vs s2_slot078_annoyed_multi5_c0.31：base action -0.4107 (17/60)；reverse decision -0.4643 (14/60)；base 轴上 reverse Δ=-0.4286
- s2_slot039_eager_rev_multi5_c-0.31 vs s2_slot039_eager_multi5_c0.31：base decision -0.8333 (17/60)；reverse warmth -0.4035 (13/60)；base 轴上 reverse Δ=0.1053

## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。
