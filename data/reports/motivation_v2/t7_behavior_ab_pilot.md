# T7-d 行为层 A/B 内部 pilot（engine layer 19 / 首版 3 词）

- 生成时间：2026-12-19T08:38:54+0800
- 范围：**internal_pilot**（自建 10 条意图脑风格 prompt，不是正式业务验收样本）
- 引擎：engine layer 19（QSA），`--fixed-experts` greedy，table sha `45a7434317b180f0…`
- baseline 两次逐字一致：10/10
- 噪声地板（baseline_b vs baseline_a 三维最大 |mean_delta|）：0.0

## 1. 判定

- 接受词（满足内部 pilot 判据）：**无**
- 内部 pilot pass：**False**

## 2. 各条件三维均值差（相对 baseline_a；0-10 分）

| 条件 | action Δ | warmth Δ | decision Δ | n_prompts |
|---|---|---|---|---|
| baseline_b_vs_a | +0.00 | +0.00 | +0.00 | 10 |
| jealous_c0.1 | +0.00 | -0.10 | -0.70 | 10 |
| jealous_c0.2 | +0.00 | -0.10 | -0.70 | 10 |
| jealous_c0.3 | +0.10 | +0.00 | -0.60 | 10 |
| afraid_c0.1 | +0.00 | -0.20 | -0.10 | 10 |
| afraid_c0.2 | +0.00 | -0.20 | -0.10 | 10 |
| afraid_c0.3 | +0.10 | -0.10 | -0.40 | 10 |
| nostalgic_c0.1 | +0.00 | -0.30 | -0.40 | 10 |
| nostalgic_c0.2 | +0.00 | -0.30 | -0.40 | 10 |
| nostalgic_c0.3 | +0.00 | -0.10 | +0.20 | 10 |

## 3. 逐词命中

| 词 | 条件 | 命中轴 |
|---|---|---|
| jealous | jealous_c0.1 | — |
| jealous | jealous_c0.2 | — |
| jealous | jealous_c0.3 | — |
| afraid | afraid_c0.1 | — |
| afraid | afraid_c0.2 | — |
| afraid | afraid_c0.3 | — |
| nostalgic | nostalgic_c0.1 | — |
| nostalgic | nostalgic_c0.2 | — |
| nostalgic | nostalgic_c0.3 | — |

## 4. 口径与局限

- 裁判为同一引擎（归零后、无注入）按固定 rubric 打分，属内部自评，不能替代人类业务验收。
- 样本仅 10 条、每格 1 次 greedy；通过仅代表「在该内部 pilot 中观察到一致方向移动」，不等于真实业务收益。
- 行为层报告 `behavior_acceptance_12.json` 如据此生成，必须标 `scope=internal_pilot`、`accepted_words` 仅含通过词。
