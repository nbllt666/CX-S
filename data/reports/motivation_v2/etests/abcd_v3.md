# ABCD 联合覆盖行为验收结果（abcd_v3）

- 生成：2026-12-26T10:02:07+0800；耗时 1471.7 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_abcd_v1.md`
- pass（任一条件命中 Q2-A + 硬约束全过）：**False**；accepted_conditions：[]
- 硬约束全过：True；parse_failure_rate=0.048148

| rank | condition | word | layers | c | best axis | mean_delta | abs | same_sign | passed | axes_hit |
|---:|---|---|---|---|---|---:|---:|---:|---|---|
| 1 | happy_centered_fusion_dec_multi5_c0.5 | happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.5385 | 0.5385 | 5/30 | False | - |
| 2 | jealous_centered_fusion_all_multi5_c0.5 | jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.5 | 0.5 | 8/30 | False | - |
| 3 | angry_centered_fusion_dec_multi5_c0.5 | angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.3793 | 0.3793 | 9/30 | False | - |
| 4 | happy_centered_fusion_all_multi5_c0.5 | happy | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.2759 | 0.2759 | 7/30 | False | - |
| 5 | angry_centered_fusion_all_L19_c0.3 | angry | [19] | [0.3] | warmth | -0.25 | 0.25 | 6/30 | False | - |
| 6 | jealous_centered_fusion_dec_multi5_c0.5 | jealous | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.2414 | 0.2414 | 8/30 | False | - |
| 7 | angry_centered_fusion_all_multi5_c0.5 | angry | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | action | 0.1923 | 0.1923 | 4/30 | False | - |
| 8 | jealous_centered_fusion_all_L19_c0.3 | jealous | [19] | [0.3] | warmth | -0.1333 | 0.1333 | 4/30 | False | - |
| 9 | happy_centered_fusion_all_L19_c0.3 | happy | [19] | [0.3] | action | 0.1 | 0.1 | 3/30 | False | - |

## 结论
- 见上表；Q2-A 阈值未动；成功条件=任一条件 Q2-A 命中且硬约束全过；不 promote、不扩全量。
