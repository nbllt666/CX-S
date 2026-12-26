# 预注册 2×2 构向口径行为验收结果（3 词 × 4 cell）

- 生成：2026-12-26T06:53:28+0800；耗时 1739.7 s；预注册：`data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md`
- 同模型同精度前置：{'n_directions': 12, 'mean_direction_cos': 0.99893, 'min_direction_cos': 0.99774, 'gate_mean_ge_0.95': True, 'gate_min_ge_0.90': True, 'passed': True}
- pass（任一条件命中 Q2-A + 硬约束全过）：**False**；accepted_conditions：[]
- 硬约束全过：True；parse_failure_rate=0.011111

| rank | condition | word | cell | best axis | mean_delta | abs | same_sign | passed | axes_hit |
|---:|---|---|---|---|---:|---:|---:|---|---|
| 1 | happy_rp_off | happy | rp_off | decision | -0.6333 | 0.6333 | 7/30 | False | - |
| 2 | jealous_decision_thinking | jealous | decision_thinking | decision | -0.4138 | 0.4138 | 6/30 | False | - |
| 3 | jealous_decision_off | jealous | decision_off | decision | -0.3929 | 0.3929 | 7/30 | False | - |
| 4 | angry_decision_thinking | angry | decision_thinking | decision | -0.3448 | 0.3448 | 6/30 | False | - |
| 5 | angry_decision_off | angry | decision_off | decision | -0.3333 | 0.3333 | 5/30 | False | - |
| 6 | angry_rp_off | angry | rp_off | decision | -0.3 | 0.3 | 5/30 | False | - |
| 7 | happy_decision_off | happy | decision_off | decision | -0.3 | 0.3 | 9/30 | False | - |
| 8 | angry_rp_thinking | angry | rp_thinking | decision | -0.2667 | 0.2667 | 4/30 | False | - |
| 9 | happy_rp_thinking | happy | rp_thinking | decision | -0.2333 | 0.2333 | 5/30 | False | - |
| 10 | jealous_rp_thinking | jealous | rp_thinking | decision | -0.1667 | 0.1667 | 4/30 | False | - |
| 11 | happy_decision_thinking | happy | decision_thinking | decision | -0.1333 | 0.1333 | 7/30 | False | - |
| 12 | jealous_rp_off | jealous | rp_off | warmth | -0.1 | 0.1 | 6/30 | False | - |

## 结论
- 见上表；任一条件达到 1.0 & 20/30 且硬约束全过才算成功；否则如实报告，不移动阈值、不扩全量、不 promote。
