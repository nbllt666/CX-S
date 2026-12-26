# ABCD v1 主验收聚合分析

- pass=False accepted=[] n=30 elapsed=5225.7s
- max |Δ|=0.7778 median=0.3897 reaches_1.0=False
- 负 decision 条件数：25/30；top4_for_aux=['jealous_best_decision_thinking_multi5_c0.5', 'angry_fusion_all_multi5_c0.2', 'jealous_fusion_all_multi5_c0.5', 'happy_best_rp_off_L19_c0.3']

## 按 A 变体

| A | n | mean abs | max abs | best |
|---|---:|---:|---:|---|
| best | 15 | 0.3932 | 0.7778 | jealous_best_decision_thinking_multi5_c0.5 (-0.7778, 9/30) |
| fusion_all | 15 | 0.4117 | 0.7333 | angry_fusion_all_multi5_c0.2 (-0.7333, 10/30) |

## 按 C 配置

| C | n | mean abs | max abs | best |
|---|---:|---:|---:|---|
| multi5_c0.5 | 6 | 0.4448 | 0.7778 | jealous_best_decision_thinking_multi5_c0.5 (-0.7778, 9/30) |
| multi5_c0.2 | 6 | 0.452 | 0.7333 | angry_fusion_all_multi5_c0.2 (-0.7333, 10/30) |
| L19_c0.3 | 6 | 0.4095 | 0.6333 | happy_best_rp_off_L19_c0.3 (-0.6333, 7/30) |
| multi5_c0.3 | 6 | 0.4264 | 0.5 | angry_fusion_all_multi5_c0.3 (-0.5, 11/30) |
| multi5_late_c0.2 | 6 | 0.2796 | 0.4483 | happy_fusion_all_multi5_late_c0.2 (-0.4483, 7/30) |

## 按词

| word | n | mean abs | max abs | best |
|---|---:|---:|---:|---|
| jealous | 10 | 0.4528 | 0.7778 | jealous_best_decision_thinking_multi5_c0.5 (-0.7778, 9/30) |
| angry | 10 | 0.4008 | 0.7333 | angry_fusion_all_multi5_c0.2 (-0.7333, 10/30) |
| happy | 10 | 0.3537 | 0.6333 | happy_best_rp_off_L19_c0.3 (-0.6333, 7/30) |

## Top 10

| rank | condition | word | A | C | best axis | mean_delta | abs | same_sign | passed |
|---:|---|---|---|---|---|---:|---:|---:|---|
| 1 | jealous_best_decision_thinking_multi5_c0.5 | jealous | best | multi5_c0.5 | decision | -0.7778 | 0.7778 | 9/30 | False |
| 2 | angry_fusion_all_multi5_c0.2 | angry | fusion_all | multi5_c0.2 | decision | -0.7333 | 0.7333 | 10/30 | False |
| 3 | jealous_fusion_all_multi5_c0.5 | jealous | fusion_all | multi5_c0.5 | decision | -0.7 | 0.7 | 8/30 | False |
| 4 | happy_best_rp_off_L19_c0.3 | happy | best | L19_c0.3 | decision | -0.6333 | 0.6333 | 7/30 | False |
| 5 | jealous_best_decision_thinking_multi5_c0.2 | jealous | best | multi5_c0.2 | decision | -0.5556 | 0.5556 | 8/30 | False |
| 6 | angry_fusion_all_multi5_c0.3 | angry | fusion_all | multi5_c0.3 | decision | -0.5 | 0.5 | 11/30 | False |
| 7 | jealous_fusion_all_multi5_c0.3 | jealous | fusion_all | multi5_c0.3 | decision | -0.5 | 0.5 | 8/30 | False |
| 8 | angry_best_decision_thinking_multi5_c0.5 | angry | best | multi5_c0.5 | decision | -0.4667 | 0.4667 | 9/30 | False |
| 9 | happy_fusion_all_multi5_late_c0.2 | happy | fusion_all | multi5_late_c0.2 | decision | -0.4483 | 0.4483 | 7/30 | False |
| 10 | jealous_best_decision_thinking_multi5_c0.3 | jealous | best | multi5_c0.3 | decision | -0.4444 | 0.4444 | 5/30 | False |
