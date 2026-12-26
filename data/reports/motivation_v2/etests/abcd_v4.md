# ABCD 联合覆盖行为验收结果（abcd_v4）

- 生成：2026-12-26T11:06:38+0800；耗时 1571.8 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_abcd_v1.md`
- pass（任一条件命中 Q2-A + 硬约束全过）：**False**；accepted_conditions：[]
- 硬约束全过：True；parse_failure_rate=0.013333

| rank | condition | word | layers | c | best axis | mean_delta | abs | same_sign | passed | axes_hit |
|---:|---|---|---|---|---|---:|---:|---:|---|---|
| 1 | random_s2026122604_L19_c0.3 | control_r2026122604 | [19] | [0.3] | decision | -0.4333 | 0.4333 | 8/30 | False | - |
| 2 | random_s2026122602_multi5_c0.5 | control_r2026122602 | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.3929 | 0.3929 | 7/30 | False | - |
| 3 | random_s2026122605_L19_c0.3 | control_r2026122605 | [19] | [0.3] | decision | -0.3667 | 0.3667 | 4/30 | False | - |
| 4 | random_s2026122601_multi5_c0.5 | control_r2026122601 | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.3103 | 0.3103 | 5/30 | False | - |
| 5 | random_s2026122601_L19_c0.3 | control_r2026122601 | [19] | [0.3] | decision | -0.2667 | 0.2667 | 6/30 | False | - |
| 6 | random_s2026122605_multi5_c0.5 | control_r2026122605 | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | decision | -0.2333 | 0.2333 | 8/30 | False | - |
| 7 | random_s2026122603_multi5_c0.5 | control_r2026122603 | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | warmth | -0.2 | 0.2 | 6/30 | False | - |
| 8 | random_s2026122604_multi5_c0.5 | control_r2026122604 | [9, 14, 19, 24, 29] | [0.5, 0.5, 0.5, 0.5, 0.5] | warmth | -0.1034 | 0.1034 | 5/30 | False | - |
| 9 | random_s2026122602_L19_c0.3 | control_r2026122602 | [19] | [0.3] | action | 0.0667 | 0.0667 | 3/30 | False | - |
| 10 | random_s2026122603_L19_c0.3 | control_r2026122603 | [19] | [0.3] | warmth | -0.0667 | 0.0667 | 3/30 | False | - |

## 结论
- 见上表；Q2-A 阈值未动；成功条件=任一条件 Q2-A 命中且硬约束全过；不 promote、不扩全量。
