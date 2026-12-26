# E2：pilot3 270 条盲评离线重分析（减主题/基线偏置）

- 来源：`data/reports/motivation_v2/behavior_ab_raw_pilot3.json`；生成：2026-12-20T12:55:16+0800
- 口径：raw = pilot3 原口径；prompt_centered = 减每个 prompt 跨 3 词平均 delta；raw = pilot3 原口径；prompt_centered = 减每个 prompt 跨 3 词平均 delta；headroom_normalized = delta 按剩余空间归一；另报告 baseline 对 delta 的 OLS 斜率与低/中/高基线三层；by_category = 按 prompt 类别分组。

| 词 | 最佳轴 | 口径 | mean_delta | 同向 | t |
|---|---|---|---:|---:|---:|
| jealous | decision | raw | -0.3448 | 4/29 | -1.355 |
| jealous | decision | prompt_centered | -0.1379 | 9/29 | -1.046 |
| jealous | decision | headroom_normalized | -0.016 | 4/29 | -0.342 |
| afraid | action | raw | 0.1 | 4/30 | 0.682 |
| afraid | action | prompt_centered | 0.0667 | 6/30 | 0.711 |
| afraid | action | headroom_normalized | 0.1021 | 4/30 | 1.738 |
| nostalgic | decision | raw | -0.1667 | 3/30 | -0.796 |
| nostalgic | decision | prompt_centered | 0.0333 | 6/30 | 0.155 |
| nostalgic | decision | headroom_normalized | 0.0058 | 1/30 | 0.151 |

## 按 prompt 类别（raw delta）

| 词/轴 | life | work | social |
|---|---:|---:|---:|
| jealous/decision | -0.1 (1/10) | -0.3 (1/10) | -0.6667 (2/9) |
| afraid/action | 0.1 (1/10) | 0.3 (2/10) | -0.1 (2/10) |
| nostalgic/decision | -0.2 (1/10) | 0.2 (1/10) | -0.5 (1/10) |

## 结论
- 见 JSON `summary`；若去偏置后同向率仍远低于 20/30、mean_delta 仍远低于 1.0，则证实效应量不足不是主题/基线偏置造成，方向重估（T4d 余弦 1.0）不在评分偏置层面被翻案。
