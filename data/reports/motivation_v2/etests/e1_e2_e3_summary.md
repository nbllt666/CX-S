# E1 / E2 / E3 结果汇总（2026-12-20）

> 目的：按用户 2026-12-20 指派对 pilot3 失败（pass=false, accepted_words=[]）做止损与归因，再决定是否走方案 4。
> 协议：ba-3axis-v1（Q1-B 30 prompt 内部意图脑、Q2-A 判据、Q4-A 同引擎归零盲评），未修改任何阈值，未 promote，106 方向保持 `draft`。

## E1：c → 行为效应量曲线（3 词 × c∈{0.1,0.2,0.3,0.5} × 30 prompt）

- 文件：`e1_c_sweep.json/.md`、`e1_raw.json`、`e1_run.log`
- 新增 c∈{0.1,0.2,0.5} 共 270 注入 + 270 裁判 = 540 GEN（1254.7 s）；c=0.3 复用 pilot3 既有结果；baseline 复用 pilot3 90 条（noise_floor=0）。
- 关键读数（每词最佳轴）：
  - jealous decision：c=0.1 −0.5517（7/30）、c=0.2 −0.5517（7/30）、c=0.3 −0.3448（4/29）、c=0.5 −0.4000（7/30）；
  - afraid best：c=0.1/0.2 decision −0.2333（4/30）、c=0.3 action +0.1000（4/30）、c=0.5 decision −0.3667（6/30）；
  - nostalgic decision：c=0.1/0.2 −0.0667（4/30）、c=0.3 −0.1667（3/30）、c=0.5 −0.1333（4/30）。
- 工程核查：c=0.1 与 c=0.2 的 90/90 输出 token 序列逐条完全一致（离散跳变/阈值，无平滑线性区）；c=0.5 时 layer19 `clamp_hit_sat=5670/5670` 全量钳位（alpha=1.5796 > clamp_hi=1.1564），为饱和点。
- **结论**：饱和点最大 |mean_delta| = **0.4000** < 1.0；最佳同向率 **7/30** << 20/30；E1 止损闸门成立（继续原 c=0.3 阶段 B 不会再产生达标点）。

## E2：pilot3 270 条盲评离线重分析（减主题/基线偏置，0 GPU）

- 文件：`e2_offline_reanalysis.json/.md`、`e2_run.log`
- 对每词最佳轴：
  - raw：jealous decision −0.3448（4/29）、afraid action +0.1000（4/30）、nostalgic decision −0.1667（3/30）；
  - prompt-centered（减每个 prompt 跨 3 词平均 delta）：jealous −0.1379（9/29）、afraid +0.0667（6/30）、nostalgic +0.0333（6/30）；
  - headroom-normalized（按 10−baseline/baseline 剩余空间归一）：jealous −0.0160（4/29）、afraid +0.1021（4/30）、nostalgic +0.0058（1/30）；
  - baseline 低/中/高三层 mean_delta 均近 0（|≤0.56|），delta 对 baseline 斜率极小或为负（+0.0035 / −0.2663 / −0.2929）→ 无证据表明存在基线/天花板偏置。
- 局限：jealous 有 1 个 prompt（p21）两次裁判解析失败被剔除（n=29）；失败原因原文是模型续写而非 JSON，不可离线恢复。
- **结论**：去偏置后同向率最高仅 9/29（仍远 <20/30），均值仍远 <1.0；效应量不足不是主题/基线偏置造成，与 T4d「余弦 1.0」一致。

## E3：同一长会话多轮、会话级稳定注入累积漂移（c=0.3，7 轮）

- 文件：`e3_session_drift.json/.md`、`e3_raw.json`、`e3_run.log`
- 协议：baseline / jealous / afraid / nostalgic 各独立引擎；前 6 轮依次输入 behavior_prompts p00..p05 累积上下文（steered 条件会话开始下发一次 STEER 并保持）；第 7 轮前归零再问 p06（撤回探针）；同引擎归零盲评。
- 关键读数：6 轮 steered 均值 delta（action/warmth/decision）jealous 0.6/0.6/0.6、afraid −0.25/−0.5/0.0、nostalgic 0.25/0.5/0.5；斜率每轮均为负或接近 0（jealous decision −0.4459/轮，afraid decision −0.4615/轮，nostalgic decision −0.3846/轮）；第 6 轮 delta 多数为 0；撤回后 delta 0~1。
- 审计：identity_ok 全 True、inject_failures=0。
- 局限：每词仅 1 条 7 轮会话、每轮 n=1；首轮 delta 为小样本单点（+1~+2）且随后衰减，不能作因果结论。
- **结论**：未观察到持续注入的多轮累积放大；不支持仅靠会话长驻把 0.3 级弱效应放大到 1.0。

## 总判断

E1 饱和点 0.40 < 1.0、E2 去偏置后同向率 ≤9/30、E3 无累积漂移 → 按用户指令「不行就方案 4」触发：不再跑原阶段 B 规模，承认当前方向表示/源文本不够强，转入**强对比源文本 + token 级重提取 + 多层表示**再测（见 `option4/` 与 `current-note.md`）。

> 后续方案4三词、全量106词阶段B与top10边界饱和复测结果见 `data/reports/motivation_v2/etests/ASK-20261220-02_final_report.md`（全部未达阈值；106 保持 draft；未改阈值/未 promote）。
