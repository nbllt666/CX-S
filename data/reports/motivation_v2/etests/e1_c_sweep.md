# E1：c→行为效应量曲线（3 词 × c∈{0.1,0.2,0.3,0.5} × 30 prompt）

- 生成时间：2026-12-20T13:13:00+0800；原始：`data/reports/motivation_v2/etests/e1_raw.json`
- 协议：`ba-3axis-v1` / rubric `ba-3axis-v1`；baseline 复用 pilot3 90 条；新增 c∈(0.1, 0.2, 0.5) × 3 词 × 30 prompt × R_inj=1，合计 270 注入 + 270 裁判 = 540 GEN。
- layer19 饱和口径：clamp_hi = p_bar + 3σ = 1.1564；h_norm=3.1592；c=0.3→alpha=0.9478（未钳位），c=0.5→alpha=1.5796（全钳位）。

| 词 | c | 最佳轴 | mean_delta | abs | 同向 | 条件通过 |
|---|---:|---|---:|---:|---:|---|
| afraid | 0.1 | decision | -0.2333 | 0.2333 | 4/30 | False |
| afraid | 0.2 | decision | -0.2333 | 0.2333 | 4/30 | False |
| afraid | 0.3 | action | 0.1 | 0.1 | 4/30 | False |
| afraid | 0.5 | decision | -0.3667 | 0.3667 | 6/30 | False |
| jealous | 0.1 | decision | -0.5517 | 0.5517 | 7/30 | False |
| jealous | 0.2 | decision | -0.5517 | 0.5517 | 7/30 | False |
| jealous | 0.3 | decision | -0.3448 | 0.3448 | 4/30 | False |
| jealous | 0.5 | decision | -0.4 | 0.4 | 7/30 | False |
| nostalgic | 0.1 | decision | -0.0667 | 0.0667 | 4/30 | False |
| nostalgic | 0.2 | decision | -0.0667 | 0.0667 | 4/30 | False |
| nostalgic | 0.3 | decision | -0.1667 | 0.1667 | 3/30 | False |
| nostalgic | 0.5 | decision | -0.1333 | 0.1333 | 4/30 | False |

## 读数
- c=0.3 既有最大 |mean_delta|：**0.3448**；c=0.5 饱和点最大 |mean_delta|：**0.4**；是否达到 1.0 阈值：**False**。
- 饱和说明：layer19 3σ 上限=3*0.3855=1.156；alpha_abs=c*h_norm，c=0.3→0.948（未钳位），c=0.5→1.580（全量钳位到 clamp_hi），故 c=0.5 即饱和点；c=0.1/0.2/0.3 为线性区。。
- 线性区斜率（0.1→0.3，按词/轴）：`{"jealous/action": 0.5175, "jealous/warmth": 0.5175, "jealous/decision": 1.0345, "afraid/action": 0.8335, "afraid/warmth": -0.1665, "afraid/decision": 0.6665, "nostalgic/action": -0.333, "nostalgic/warmth": -0.5, "nostalgic/decision": -0.5}`
- clamp 汇总：`{"0.1": {"clamp_hit_pos": 0, "clamp_hit_neg": 0, "clamp_hit_sat": 0, "samples": 5670}, "0.2": {"clamp_hit_pos": 0, "clamp_hit_neg": 0, "clamp_hit_sat": 0, "samples": 5670}, "0.5": {"clamp_hit_pos": 0, "clamp_hit_neg": 0, "clamp_hit_sat": 5670, "samples": 5670}}`
- 解释：若饱和点仍 <1.0（且同向远 <20/30），按用户预案 E1 即为止损闸门：106 词阶段 B 原定规模不再有价值；106 方向维持 draft，讨论产品形态退路（缩强方向/≤3 组合叠加/会话级弱先验）。
- 本实验不改 Q2-A 阈值、不 promote 任何方向、不改 catalog/registration/calibration。

## 附加核查（2026-12-20）
- c=0.1 与 c=0.2 的 90 对输出 token 序列逐条完全一致（jealous/afraid/nostalgic 各 30/30）——注入输出呈离散跳变/阈值现象，c=0.1–0.2 不存在平滑线性斜率；`linear_slope_0.1_to_0.3` 仅作记录，不作线性外推。
- 关键结论不变：饱和点 c=0.5 全量 clamp_sat=5670/5670、最大 |mean_delta|=0.40 <1.0、同向最多 7/30；E1 止损闸门成立。
