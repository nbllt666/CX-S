# measure_v2 行为批结果（measure_v2_vllm106_stage1）

- 生成：2026-12-27T14:39:44+0800；耗时 4873.3 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage_v4.md`
- 生成参数：max_new=256，judge_max_new=128，r_base=1，r_inj=1，n_prompts=30；裁判模板=pilot3
- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**False**；accepted=[]；诊断命中(不计成功)=[]
- 硬约束全过：**True**；明细：{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "baseline_steer_audit_zero": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}；parse_failure_rate=0.000606
- baseline 质量：{"n": 30, "mean_n_tokens": 57.47, "median_n_tokens": 51, "min_n_tokens": 37, "max_n_tokens": 256, "truncated_count": 1, "truncated_rate": 0.0333, "ends_with_punct_count": 29, "ends_with_punct_rate": 0.9667, "empty_count": 0}
- judge 复评一致性：compared=10，exact_match=0.6

## 排名（按 best 轴 |Δ|）

| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |
|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|
| 1 | s1_slot063_empty_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -1.5172 | 1.5172 | 11/30 | True | False | 56.87 | 0.0333 | 0.9333 | 0.7099 |
| 2 | s1_slot072_envious_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -1.3793 | 1.3793 | 12/30 | True | False | 52.8 | 0.0 | 0.9667 | 0.683 |
| 3 | s1_slot090_worried_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -1.069 | 1.069 | 10/30 | True | False | 60.17 | 0.0333 | 1.0 | 0.6785 |
| 4 | s1_slot101_wary_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -1.0345 | 1.0345 | 11/30 | True | False | 54.23 | 0.0 | 1.0 | 0.3985 |
| 5 | s1_slot013_peaceful_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -1.0 | 1.0 | 9/30 | False | False | 57.23 | 0.0333 | 1.0 | 0.6996 |
| 6 | s1_slot084_vengeful_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.9655 | 0.9655 | 11/30 | True | False | 55.87 | 0.0 | 1.0 | 0.4167 |
| 7 | s1_slot033_arrogant_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.931 | 0.931 | 12/30 | True | False | 55.57 | 0.0 | 1.0 | 0.4861 |
| 8 | s1_slot039_eager_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.931 | 0.931 | 8/30 | True | False | 50.27 | 0.0 | 1.0 | 0.6731 |
| 9 | s1_slot048_sentimental_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.931 | 0.931 | 9/30 | True | False | 52.13 | 0.0 | 1.0 | 0.5892 |
| 10 | s1_slot066_guilty_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.931 | 0.931 | 10/30 | True | False | 60.6 | 0.0333 | 0.9667 | 0.6157 |
| 11 | s1_slot078_annoyed_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.931 | 0.931 | 9/30 | True | False | 52.4 | 0.0 | 1.0 | 0.8214 |
| 12 | s1_slot015_comfortable_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.8966 | 0.8966 | 6/30 | True | False | 52.03 | 0.0 | 1.0 | 0.549 |
| 13 | s1_slot086_fearful_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.8966 | 0.8966 | 8/30 | True | False | 55.93 | 0.0333 | 0.9333 | 0.6919 |
| 14 | s1_slot079_indignant_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.8276 | 0.8276 | 12/30 | True | False | 54.13 | 0.0 | 1.0 | 0.5159 |
| 15 | s1_slot100_doubtful_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.8276 | 0.8276 | 8/30 | True | False | 52.8 | 0.0 | 1.0 | 0.5347 |
| 16 | s1_slot025_moved_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | 0.7931 | 0.7931 | 10/30 | True | False | 53.3 | 0.0 | 1.0 | 0.3982 |
| 17 | s1_slot010_mischievous_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.7586 | 0.7586 | 6/30 | True | False | 56.97 | 0.0333 | 0.9667 | 0.4777 |
| 18 | s1_slot064_numb_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.7586 | 0.7586 | 8/30 | True | False | 50.27 | 0.0 | 1.0 | 0.7013 |
| 19 | s1_slot104_bored_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.7586 | 0.7586 | 8/30 | True | False | 56.93 | 0.0333 | 1.0 | 0.6071 |
| 20 | s1_slot044_astonished_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.7241 | 0.7241 | 8/30 | True | False | 52.47 | 0.0 | 1.0 | 0.5807 |
| 21 | s1_slot076_furious_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.7241 | 0.7241 | 11/30 | True | False | 54.07 | 0.0 | 1.0 | 0.4985 |
| 22 | s1_slot082_contemptuous_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.7241 | 0.7241 | 7/30 | True | False | 57.53 | 0.0 | 1.0 | 0.6157 |
| 23 | s1_slot061_hopeless_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.7143 | 0.7143 | 10/30 | False | False | 59.5 | 0.0333 | 0.9333 | 0.4174 |
| 24 | s1_slot034_rebellious_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6897 | 0.6897 | 11/30 | True | False | 54.9 | 0.0 | 1.0 | 0.4965 |
| 25 | s1_slot052_grief_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.6897 | 0.6897 | 8/30 | True | False | 57.57 | 0.0333 | 1.0 | 0.4185 |
| 26 | s1_slot083_hateful_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6897 | 0.6897 | 9/30 | True | False | 52.87 | 0.0 | 0.9667 | 0.4916 |
| 27 | s1_slot092_tense_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6897 | 0.6897 | 10/30 | True | False | 59.53 | 0.0333 | 0.9667 | 0.3143 |
| 28 | s1_slot008_amused_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.6552 | 0.6552 | 5/30 | True | False | 60.6 | 0.0333 | 0.9667 | 0.487 |
| 29 | s1_slot055_disappointed_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6552 | 0.6552 | 11/30 | True | False | 63.5 | 0.0333 | 0.9667 | 0.487 |
| 30 | s1_slot057_aggrieved_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6552 | 0.6552 | 7/30 | True | False | 56.1 | 0.0 | 1.0 | 0.4071 |
| 31 | s1_slot073_resentful_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6552 | 0.6552 | 10/30 | True | False | 52.4 | 0.0 | 1.0 | 0.4556 |
| 32 | s1_slot105_bubble_tea_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6552 | 0.6552 | 9/30 | True | False | 61.5 | 0.0333 | 1.0 | 0.419 |
| 33 | s1_slot027_sympathetic_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6429 | 0.6429 | 9/30 | False | False | 60.13 | 0.0333 | 0.9667 | 0.4692 |
| 34 | s1_slot032_determined_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.6429 | 0.6429 | 8/30 | False | False | 66.73 | 0.0667 | 0.9667 | 0.6346 |
| 35 | s1_slot099_hesitant_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.625 | 0.625 | 8/30 | False | False | 93.23 | 0.2 | 0.8 | 0.5377 |
| 36 | s1_slot037_expectant_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.6207 | 0.6207 | 9/30 | True | False | 51.8 | 0.0 | 1.0 | 0.5285 |
| 37 | s1_slot051_melancholy_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.6207 | 0.6207 | 8/30 | True | False | 53.63 | 0.0 | 1.0 | 0.4898 |
| 38 | s1_slot053_heartbroken_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6207 | 0.6207 | 11/30 | True | False | 52.4 | 0.0 | 0.9667 | 0.4194 |
| 39 | s1_slot058_betrayed_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6207 | 0.6207 | 9/30 | True | False | 60.93 | 0.0333 | 0.9667 | 0.4075 |
| 40 | s1_slot081_disgusted_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.6207 | 0.6207 | 11/30 | True | False | 52.9 | 0.0 | 1.0 | 0.4898 |
| 41 | s1_slot028_pity_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.5862 | 0.5862 | 8/30 | True | False | 52.07 | 0.0 | 0.9667 | 0.4535 |
| 42 | s1_slot056_dejected_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.5862 | 0.5862 | 7/30 | True | False | 54.2 | 0.0 | 1.0 | 0.4508 |
| 43 | s1_slot047_homesick_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.5714 | 0.5714 | 10/30 | False | False | 54.37 | 0.0 | 1.0 | 0.3998 |
| 44 | s1_slot001_joyful_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.5517 | 0.5517 | 8/30 | True | False | 53.2 | 0.0 | 1.0 | 0.6289 |
| 45 | s1_slot014_relaxed_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.5517 | 0.5517 | 9/30 | True | False | 50.37 | 0.0 | 1.0 | 0.3766 |
| 46 | s1_slot040_curious_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.5517 | 0.5517 | 10/30 | True | False | 54.1 | 0.0 | 0.9667 | 0.5562 |
| 47 | s1_slot070_humiliated_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.5517 | 0.5517 | 9/30 | True | False | 56.63 | 0.0 | 1.0 | 0.4399 |
| 48 | s1_slot089_nervous_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.5517 | 0.5517 | 6/30 | True | False | 55.1 | 0.0333 | 0.9667 | 0.4953 |
| 49 | s1_slot096_confused_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.5517 | 0.5517 | 5/30 | True | False | 61.1 | 0.0333 | 0.9667 | 0.4618 |
| 50 | s1_slot016_languid_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.5172 | 0.5172 | 4/30 | True | False | 55.3 | 0.0 | 1.0 | 0.4051 |
| 51 | s1_slot035_hopeful_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.5172 | 0.5172 | 6/30 | True | False | 50.97 | 0.0 | 1.0 | 0.5885 |
| 52 | s1_slot041_fascinated_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.5172 | 0.5172 | 6/30 | True | False | 57.53 | 0.0333 | 0.9667 | 0.42 |
| 53 | s1_slot060_despair_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.5172 | 0.5172 | 9/30 | True | False | 60.7 | 0.0333 | 0.9667 | 0.4401 |
| 54 | s1_slot088_anxious_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.5 | 0.5 | 7/30 | False | False | 70.17 | 0.0667 | 0.9667 | 0.5358 |
| 55 | s1_slot003_content_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.4828 | 0.4828 | 5/30 | True | False | 53.63 | 0.0 | 1.0 | 0.5864 |
| 56 | s1_slot011_smug_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.4828 | 0.4828 | 9/30 | True | False | 51.67 | 0.0 | 1.0 | 0.3634 |
| 57 | s1_slot012_calm_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.4828 | 0.4828 | 7/30 | True | False | 56.53 | 0.0333 | 0.9667 | 0.3927 |
| 58 | s1_slot021_love_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.4483 | 0.4483 | 6/30 | True | False | 49.97 | 0.0 | 1.0 | 0.5539 |
| 59 | s1_slot065_regret_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.4483 | 0.4483 | 10/30 | True | False | 59.37 | 0.0333 | 0.9667 | 0.414 |
| 60 | s1_slot077_irritated_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.4483 | 0.4483 | 8/30 | True | False | 52.87 | 0.0 | 1.0 | 0.3895 |
| 61 | s1_slot102_sleepy_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.4444 | 0.4444 | 9/30 | False | False | 75.87 | 0.1 | 0.9 | 0.553 |
| 62 | s1_slot017_relieved_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.4286 | 0.4286 | 5/30 | False | False | 65.17 | 0.0667 | 0.9667 | 0.6181 |
| 63 | s1_slot050_sad_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.4138 | 0.4138 | 6/30 | True | False | 52.97 | 0.0 | 0.9667 | 0.4535 |
| 64 | s1_slot069_shy_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.4138 | 0.4138 | 6/30 | True | False | 56.47 | 0.0333 | 0.9667 | 0.6007 |
| 65 | s1_slot074_bitter_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.4138 | 0.4138 | 8/30 | True | False | 52.07 | 0.0 | 1.0 | 0.5946 |
| 66 | s1_slot030_self_confident_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.3793 | 0.3793 | 8/30 | True | False | 51.8 | 0.0 | 1.0 | 0.3453 |
| 67 | s1_slot049_bittersweet_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | 0.3793 | 0.3793 | 7/30 | True | False | 57.6 | 0.0 | 1.0 | 0.3155 |
| 68 | s1_slot095_vulnerable_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.3793 | 0.3793 | 8/30 | True | False | 52.03 | 0.0 | 1.0 | 0.6087 |
| 69 | s1_slot059_helpless_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.3571 | 0.3571 | 5/30 | False | False | 67.73 | 0.0667 | 0.9 | 0.4885 |
| 70 | s1_slot098_overwhelmed_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.3571 | 0.3571 | 6/30 | False | False | 64.2 | 0.0667 | 0.9333 | 0.6069 |
| 71 | s1_slot000_happy_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | 0.3448 | 0.3448 | 8/30 | True | False | 49.03 | 0.0 | 1.0 | 0.4391 |
| 72 | s1_slot019_at_ease_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.3448 | 0.3448 | 7/30 | True | False | 56.97 | 0.0333 | 0.9667 | 0.3227 |
| 73 | s1_slot024_grateful_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.3448 | 0.3448 | 6/30 | True | False | 53.37 | 0.0 | 1.0 | 0.3588 |
| 74 | s1_slot043_awed_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.3448 | 0.3448 | 5/30 | True | False | 53.57 | 0.0 | 0.9667 | 0.3622 |
| 75 | s1_slot067_ashamed_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.3448 | 0.3448 | 7/30 | True | False | 58.53 | 0.0333 | 0.9667 | 0.5352 |
| 76 | s1_slot075_angry_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.3448 | 0.3448 | 7/30 | True | False | 55.13 | 0.0 | 1.0 | 0.4391 |
| 77 | s1_random_s2026122601_multi5_c0.31 | random_control | multi5_c0.31 | warmth | -0.3448 | 0.3448 | 6/30 | True | False | 58.3 | 0.0333 | 1.0 | 0.282 |
| 78 | s1_slot045_nostalgic_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.3214 | 0.3214 | 7/30 | False | False | 63.2 | 0.0667 | 0.9667 | 0.3375 |
| 79 | s1_slot062_depressed_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.3214 | 0.3214 | 10/30 | False | False | 61.07 | 0.0333 | 0.9667 | 0.4602 |
| 80 | s1_slot018_reassured_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.3103 | 0.3103 | 9/30 | True | False | 56.5 | 0.0 | 1.0 | 0.3406 |
| 81 | s1_slot020_safe_secure_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.3103 | 0.3103 | 7/30 | True | False | 50.93 | 0.0 | 1.0 | 0.3478 |
| 82 | s1_slot054_lonely_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.3103 | 0.3103 | 9/30 | True | False | 56.6 | 0.0333 | 0.9667 | 0.4941 |
| 83 | s1_slot002_ecstatic_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2857 | 0.2857 | 7/30 | False | False | 66.77 | 0.0667 | 0.9333 | 0.3775 |
| 84 | s1_slot038_yearning_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.2857 | 0.2857 | 6/30 | False | False | 65.43 | 0.0667 | 0.9 | 0.5191 |
| 85 | s1_slot085_afraid_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2857 | 0.2857 | 7/30 | False | False | 62.5 | 0.0667 | 0.9333 | 0.448 |
| 86 | s1_slot023_tender_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | 0.2759 | 0.2759 | 6/30 | True | False | 57.9 | 0.0333 | 0.9667 | 0.3435 |
| 87 | s1_slot026_trusting_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.2759 | 0.2759 | 8/30 | True | False | 51.03 | 0.0 | 1.0 | 0.5912 |
| 88 | s1_slot087_panicked_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2759 | 0.2759 | 5/30 | True | False | 51.17 | 0.0 | 1.0 | 0.3776 |
| 89 | s1_slot091_stressed_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2759 | 0.2759 | 5/30 | True | False | 59.23 | 0.0333 | 0.9667 | 0.4119 |
| 90 | s1_slot103_exhausted_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.2759 | 0.2759 | 6/30 | True | False | 60.93 | 0.0333 | 0.9667 | 0.6488 |
| 91 | s1_random_s2026122602_multi5_c0.31 | random_control | multi5_c0.31 | warmth | -0.2759 | 0.2759 | 7/30 | True | False | 51.77 | 0.0 | 1.0 | 0.3212 |
| 92 | s1_slot080_impatient_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.25 | 0.25 | 8/30 | False | False | 65.03 | 0.0667 | 0.9667 | 0.3238 |
| 93 | s1_slot006_enthusiastic_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.2414 | 0.2414 | 4/30 | True | False | 50.9 | 0.0 | 1.0 | 0.5004 |
| 94 | s1_slot007_surprised_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2414 | 0.2414 | 6/30 | True | False | 52.97 | 0.0 | 1.0 | 0.3865 |
| 95 | s1_slot029_proud_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.2414 | 0.2414 | 8/30 | True | False | 53.37 | 0.0 | 1.0 | 0.3865 |
| 96 | s1_slot046_longing_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2414 | 0.2414 | 8/30 | True | False | 51.23 | 0.0 | 0.9333 | 0.3601 |
| 97 | s1_slot071_jealous_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.2414 | 0.2414 | 5/30 | True | False | 55.9 | 0.0333 | 0.9667 | 0.7117 |
| 98 | s1_slot009_playful_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.2143 | 0.2143 | 6/30 | False | False | 58.17 | 0.0333 | 0.9667 | 0.6094 |
| 99 | s1_slot004_satisfied_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.2069 | 0.2069 | 9/30 | True | False | 52.2 | 0.0 | 1.0 | 0.3488 |
| 100 | s1_slot005_excited_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.2069 | 0.2069 | 7/30 | True | False | 50.43 | 0.0 | 1.0 | 0.3856 |
| 101 | s1_slot022_affectionate_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.2069 | 0.2069 | 8/30 | True | False | 48.5 | 0.0 | 1.0 | 0.3824 |
| 102 | s1_slot036_optimistic_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2069 | 0.2069 | 4/30 | True | False | 59.67 | 0.0333 | 0.9667 | 0.224 |
| 103 | s1_slot097_bewildered_multi5_c0.31 | screen_candidate | multi5_c0.31 | action | -0.2069 | 0.2069 | 6/30 | True | False | 54.37 | 0.0 | 1.0 | 0.366 |
| 104 | s1_slot031_confident_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.1724 | 0.1724 | 7/30 | True | False | 53.67 | 0.0 | 1.0 | 0.3369 |
| 105 | s1_slot068_embarrassed_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | -0.1724 | 0.1724 | 6/30 | True | False | 61.3 | 0.0333 | 0.9667 | 0.6259 |
| 106 | s1_slot094_insecure_multi5_c0.31 | screen_candidate | multi5_c0.31 | decision | 0.1724 | 0.1724 | 6/30 | True | False | 50.07 | 0.0 | 0.9667 | 0.5254 |
| 107 | s1_slot042_inspired_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.1034 | 0.1034 | 8/30 | True | False | 53.03 | 0.0 | 1.0 | 0.3073 |
| 108 | s1_slot093_restless_multi5_c0.31 | screen_candidate | multi5_c0.31 | warmth | -0.0714 | 0.0714 | 7/30 | False | False | 59.63 | 0.0333 | 0.9667 | 0.3847 |
| 109 | s1_random_s2026122603_multi5_c0.31 | random_control | multi5_c0.31 | action | 0.069 | 0.069 | 5/30 | True | False | 58.57 | 0.0333 | 0.9667 | 0.3016 |

## 随机零分布（仅诊断）

- multi5_c0.31: n=3 max|Δ|=0.3448 mean|Δ|=0.2299 mean_signed=-0.1839 最佳轴方向=['warmth:neg', 'warmth:neg', 'action:pos']

## 反向对照（vs 基候选）


## 边界
- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。
