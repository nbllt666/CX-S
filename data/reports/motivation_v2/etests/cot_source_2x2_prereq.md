# 预注册 2×2 诊断：同模型同精度前置结果

- 时间：2026-12-26T06:24:13+0800；预注册：`data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md`
- 12 个方向 Q4↔BF16 余弦：均值 **0.99893**（≥0.95），最小 **0.99774**（≥0.9）；insufficient=0；**gate_passed=True**

| word | cell | cos(Q4,BF16) | Q4 valid pairs | Q4 pair cos mean/min | BF16 valid pairs |
|---|---|---:|---:|---|---:|
| angry | rp_off | 0.9992 | 8 | 0.7342/0.6644 | 8 |
| angry | rp_thinking | 0.99936 | 8 | 0.7944/0.6867 | 8 |
| angry | decision_off | 0.99915 | 8 | 0.5701/0.5041 | 8 |
| angry | decision_thinking | 0.99945 | 8 | 0.6207/0.5454 | 8 |
| jealous | rp_off | 0.99885 | 8 | 0.6066/0.5593 | 8 |
| jealous | rp_thinking | 0.99932 | 8 | 0.7853/0.6544 | 8 |
| jealous | decision_off | 0.99774 | 8 | 0.3741/0.2732 | 8 |
| jealous | decision_thinking | 0.99894 | 8 | 0.4815/0.2923 | 8 |
| happy | rp_off | 0.99879 | 8 | 0.559/0.4188 | 8 |
| happy | rp_thinking | 0.99927 | 8 | 0.7598/0.5161 | 8 |
| happy | decision_off | 0.99835 | 8 | 0.3926/0.3132 | 8 |
| happy | decision_thinking | 0.99877 | 8 | 0.3874/0.2313 | 8 |

## 方向与本轮 T5 BF16 方向余弦（诊断）

- angry:rp_off: 0.7613
- angry:rp_thinking: 0.4004
- angry:decision_off: 0.199
- angry:decision_thinking: 0.2504
- jealous:rp_off: 0.5447
- jealous:rp_thinking: 0.4279
- jealous:decision_off: 0.0521
- jealous:decision_thinking: 0.0999
- happy:rp_off: -0.048
- happy:rp_thinking: 0.0534
- happy:decision_off: 0.0118
- happy:decision_thinking: 0.0567

## 段统计

- angry:rp_off: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 88.8, 'seg_tokens_mean': 124.4, 'think_end_missing': 0}
- angry:rp_thinking: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 238.9, 'seg_tokens_mean': 512.0, 'think_end_missing': 16}
- angry:decision_off: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 73.7, 'seg_tokens_mean': 105.6, 'think_end_missing': 0}
- angry:decision_thinking: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 271.8, 'seg_tokens_mean': 512.0, 'think_end_missing': 16}
- jealous:rp_off: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 89.9, 'seg_tokens_mean': 124.8, 'think_end_missing': 0}
- jealous:rp_thinking: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 245.6, 'seg_tokens_mean': 512.0, 'think_end_missing': 16}
- jealous:decision_off: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 74.6, 'seg_tokens_mean': 110.4, 'think_end_missing': 0}
- jealous:decision_thinking: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 267.1, 'seg_tokens_mean': 512.0, 'think_end_missing': 16}
- happy:rp_off: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 84.0, 'seg_tokens_mean': 116.1, 'think_end_missing': 0}
- happy:rp_thinking: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 240.9, 'seg_tokens_mean': 512.0, 'think_end_missing': 16}
- happy:decision_off: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 80.5, 'seg_tokens_mean': 116.0, 'think_end_missing': 0}
- happy:decision_thinking: {'n_seq': 16, 'n_valid_seq': 16, 'n_selected_mean': 271.8, 'seg_tokens_mean': 512.0, 'think_end_missing': 16}
