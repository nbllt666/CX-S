# ABCD 联合覆盖行为验收结果（abcd_v2）

- 生成：2026-12-26T09:36:51+0800；耗时 3293.3 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_abcd_v1.md`
- pass（任一条件命中 Q2-A + 硬约束全过）：**False**；accepted_conditions：[]
- 硬约束全过：False；parse_failure_rate=0.05

| rank | condition | word | layers | c | best axis | mean_delta | abs | same_sign | passed | axes_hit |
|---:|---|---|---|---|---|---:|---:|---:|---|---|
| 1 | control_random_L19_c0.3 | control | [19] | [0.3] | decision | -0.6552 | 0.6552 | 9/30 | False | - |
| 2 | angry_tailslice32_multi5_c0.5 | angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.6429 | 0.6429 | 8/30 | False | - |
| 3 | happy_prompt_last_decision_multi5_c0.5 | happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.5517 | 0.5517 | 9/30 | False | - |
| 4 | jealous_tailslice32_multi5_c0.5 | jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.5357 | 0.5357 | 9/30 | False | - |
| 5 | angry_topnorm10_multi5_c0.5 | angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.5172 | 0.5172 | 8/30 | False | - |
| 6 | happy_last1_multi5_c0.5 | happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | warmth | -0.5172 | 0.5172 | 8/30 | False | - |
| 7 | control_random_multi5_c0.5 | control | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.4643 | 0.4643 | 8/30 | False | - |
| 8 | reverse_fusion_jealous_multi5_c0.5 | reverse_jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | action | -0.3704 | 0.3704 | 6/30 | False | - |
| 9 | angry_alltokens_multi5_c0.5 | angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | warmth | -0.3448 | 0.3448 | 7/30 | False | - |
| 10 | reverse_fusion_angry_multi5_c0.5 | reverse_angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.3214 | 0.3214 | 9/30 | False | - |
| 11 | jealous_last1_multi5_c0.5 | jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | warmth | -0.3103 | 0.3103 | 7/30 | False | - |
| 12 | angry_prompt_last_decision_multi5_c0.5 | angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.2759 | 0.2759 | 6/30 | False | - |
| 13 | jealous_topnorm10_multi5_c0.5 | jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.2414 | 0.2414 | 5/30 | False | - |
| 14 | happy_alltokens_multi5_c0.5 | happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.2414 | 0.2414 | 7/30 | False | - |
| 15 | reverse_fusion_happy_multi5_c0.5 | reverse_happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | warmth | -0.2222 | 0.2222 | 6/30 | False | - |
| 16 | happy_tailslice32_multi5_c0.5 | happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.1724 | 0.1724 | 3/30 | False | - |
| 17 | happy_topnorm10_multi5_c0.5 | happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.1724 | 0.1724 | 5/30 | False | - |
| 18 | jealous_alltokens_multi5_c0.5 | jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | warmth | 0.1429 | 0.1429 | 6/30 | False | - |
| 19 | jealous_prompt_last_decision_multi5_c0.5 | jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.1429 | 0.1429 | 7/30 | False | - |
| 20 | angry_last1_multi5_c0.5 | angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.1379 | 0.1379 | 5/30 | False | - |

## 结论
- 见上表；Q2-A 阈值未动；成功条件=任一条件 Q2-A 命中且硬约束全过；不 promote、不扩全量。
