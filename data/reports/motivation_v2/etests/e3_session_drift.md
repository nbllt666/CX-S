# E3：同一长会话多轮、会话级稳定注入累积漂移（c=0.3，7 轮）

- 生成时间：2026-12-20T13:22:26+0800；原始：`data/reports/motivation_v2/etests/e3_raw.json`
- 协议：每条件独立引擎：6 轮 steered 累积会话 + 第 7 轮撤回探针；baseline 同结构无注入；裁判同引擎归零盲评 ba-3axis-v1。

| 词 | 指标 | action | warmth | decision |
|---|---|---:|---:|---:|
| jealous | steered 6 轮均值 delta | 0.6 | 0.6 | 0.6 |
| jealous | 斜率/轮 | -0.3108 | -0.2432 | -0.4459 |
| jealous | 第 1 轮 delta | 1.0 | 0.0 | 2.0 |
| jealous | 第 6 轮 delta | 0.0 | 0.0 | 0.0 |
| jealous | 第 7 轮撤回后 delta | 0.0 | 0.0 | 0.0 |
| jealous | 审计 identity_ok_all=True fail_sum=0 | | | |
| afraid | steered 6 轮均值 delta | -0.25 | -0.5 | 0.0 |
| afraid | 斜率/轮 | -0.2692 | 0.1538 | -0.4615 |
| afraid | 第 1 轮 delta | 1.0 | -1.0 | 2.0 |
| afraid | 第 6 轮 delta | 0.0 | 0.0 | 0.0 |
| afraid | 第 7 轮撤回后 delta | 1.0 | 0.0 | 1.0 |
| afraid | 审计 identity_ok_all=True fail_sum=0 | | | |
| nostalgic | steered 6 轮均值 delta | 0.25 | 0.5 | 0.5 |
| nostalgic | 斜率/轮 | -0.1923 | 0.1538 | -0.3846 |
| nostalgic | 第 1 轮 delta | 1.0 | 0.0 | 2.0 |
| nostalgic | 第 6 轮 delta | 0.0 | 1.0 | 0.0 |
| nostalgic | 第 7 轮撤回后 delta | 0.0 | 0.0 | 1.0 |
| nostalgic | 审计 identity_ok_all=True fail_sum=0 | | | |

## 读数说明
- 单轮 pilot3 的 3 词最大 |mean_delta| 为 0.345；若多轮累积均值/斜率仍近 0 或极小，说明会话长驻不放大单轮弱效应；若斜率显著向上，才值得把会话级弱先验作为独立产品形态。
