# Option 4 三词重提取复测汇总（2026-12-20）

> 背景：E1/E2/E3 判定效应不足（饱和点最大 |mean_delta| 0.40 < 1.0；去偏置后同向率 ≤9/30；多轮无累积放大）→ 按人工指令「不行就方案 4」执行方向重选/重提取，不移动阈值、不 promote。

## 候选 1：强对比源文本（12 对/词，A 情绪场景 vs B 中性对照）token 级方向 → 5 层同时注入

- 语料：`build/motivation_v2/emotion171/option4/stories_contrast/`（3 词 × 12 对 =72 条）
- 提取：native-bf16 5 层（HF 10/15/20/25/30），`data/generated/emotion171/option4/token_level_contrast/`（318.5 s，72/72 usable）
- 方向：A−B 内容 token 均值差（L20 与旧 T5 layer19 余弦：jealous 0.10 / afraid 0.40 / nostalgic −0.11；12 对平均 pair cos 0.66–0.77）
- 候选表：`data/generated/emotion171/option4/steer_vectors_loadable_contrast_multilayer.json`（engine layers 9/14/19/24/29）
- 行为验收（同协议 ba-3axis-v1，c=0.3，N=30，R_inj=2，同引擎归零盲评）：
  - `pass=false`、`accepted_words=[]`；硬约束全过（identity 180/180、failures 0、judge parse 12/282=4.26%<5%、zero 通过）
  - 最佳轴：jealous decision **−0.3793**（6/30）、afraid decision **−0.5185**（9/30）、nostalgic action **+0.1071**（4/30）
- 结论：相对 pilot3（best 0.345/5-of-30）只小幅提高（afraid 决策轴到 0.52 / 9-of-30），仍远低于 1.0 / 20-of-30。
- 文件：`data/reports/motivation_v2/option4/behavior_acceptance_pilot4_contrast_multilayer.{json,md}`、`behavior_ab_raw_pilot4_contrast_multilayer.json`、`data/reports/motivation_v2/etests/option4_pilot_contrast_multi.log`。

## 候选 2：既有 token_level 480 篇内容 token 方向 → 5 层同时注入

- 数据：`data/generated/emotion171/token_level/`（12 词 ×20 主题×2 篇；3 词配对方向）
- 候选表：`data/generated/emotion171/option4/steer_vectors_loadable_token_paired_multilayer.json`（5 层）
- 行为验收同协议：
  - `pass=false`、`accepted_words=[]`；硬约束全过（identity 180/180、failures 0、parse 10/280=3.57%<5%）
  - 最佳轴：jealous decision **−0.5172**（10/30）、afraid decision **−0.2857**（8/30）、nostalgic decision **−0.2857**（8/30）
- 结论：同样只把最好读数推到 ~0.52 / 10-of-30，距离 1.0 / 20-of-30 仍有量级差距。
- 文件：`data/reports/motivation_v2/option4/behavior_acceptance_pilot4_token_paired_multilayer.{json,md}`、`behavior_ab_raw_pilot4_token_paired_multilayer.json`、`data/reports/motivation_v2/etests/option4_pilot_token_multi.log`。

## 全量 106 词对比源文本重提取 + 阶段 B 初筛档（完成）

- 语料：`make_all106_contrast_stories.py` → `stories_contrast_all/`（106 词；3 失败词复用 12 对手工对，其余 103 词 8 对模板，共 1720 条全部 usable，prompt_version=option4_generic_contrast_v1）。
- 提取：native-bf16 5 层，1720/1720，18 chunks，3885.4 s（日志 `etests/option4_extract_all106.log`）。
- 方向：`build_contrast_directions_all.py` 计算 A−B token 内容均值差后**按 T5 同口径减 106 词全局均值中心化**（中心化前 pairwise cos mean 0.921 高度共线；中心化后 0.006、与 T5 cosine mean 0.2725、L20 pair cos 0.9681）；单层表 `steer_vectors_loadable_full106_contrast_single.json`（38 MB，sha `244e71afe2fce998…`，layer19）与 5 层表 `..._multi.json`。
- 全量阶段 B 初筛档（`stage_b_full.py --table ...contrast_single.json`，c=0.3，R_inj=1，N=30）：3,180 注入 + 3,180 裁判 + baseline 复用 pilot3 90；总耗时 13,759.0 s（3h49m）。
  - **`pass=false`、`accepted_words=[]`（0/106）**；硬约束全过（identity_ok 3180/3180、inject_failures=0、zero OK、parse failures 68/3180=2.14%<5%、judge 无 steer_audit）。
  - best |mean_delta|：**max=0.7241**（languid decision −0.7241，9/30）、median=0.2414、mean=0.2842；≥1.0 词数 0、≥0.5 词数 15；best same-sign max=10/30（numb、bubble_tea），≥20/30 词数 0。
  - 轴分布：82/106 词最佳轴为 decision（top30 全为负 decision 偏移）；action 10、warmth 14。
  - 产物：`data/reports/motivation_v2/etests/full106/{behavior_acceptance_106_initial.json,.md,stage_b_analysis.json,.md,behavior_ab_raw_106_initial.json,stage_b_contrast_single.log}`。
- 结论：全量 106 词下即使使用更强对比源文本重提取与中心化，仍无任何词达到 Q2-A 阈值（0/106；max 0.7241/同向 9–10/30）；且存在跨词的泛化负 decision 偏移（82/106 最佳轴 decision，top30 全负），说明当前方向族在注入层 19/同引擎盲评协议下效应量整体远低阈值。106 方向保持 `draft`、injectable=0，不 promote；给出产品形态退路讨论依据（缩强方向 / ≤3 组合叠加 / 会话级弱先验）。

## 判断与下一步

- 两个表示/层约定更强候选仍不达标（best |mean_delta| ~0.52，同向 ≤10/30；阈值 1.0 / 20-of-30）→「方向表示/源文本不够强」不是唯一瓶颈（当前模型 + 同引擎盲评协议下注入效应上限约 0.5 分）。
- 按人工 2026-12-20 21:50 离线前指令：「现在的工作完成后直接开始全量（全量=全规模）」+「不行就方案 4 重新提取再测」→ 继续执行全量 106 词的对比源文本重提取并启动全量阶段 B 初筛档；不修改阈值、不自动 promote，106 方向保持 draft。

## 边界词饱和复测（top10，c=0.5，R_inj=2，完成）

- 选择：全量 106 词初筛 top10（selection bias=True，诊断性，不 promote）；c=0.5 饱和档，R_inj=2，600 注入+600 裁判，2726.5 s。
- 结果：**`pass=false`、`accepted=[]`（0/10）**；硬约束全过（parse 18/600=3.0%）；best |Δ|：numb 0.5333（7/30）、anxious 0.5172（8/30）、helpless 0.4828（7/30）、bubble_tea 0.4483（7/30）、insecure/jealous 0.4286（6/30）、inspired/ashamed 0.4000（6/30）、languid 0.3214（4/30）、reassured action 0.2333（5/30）。
- 产物：`data/reports/motivation_v2/etests/full106/boundary_retest_c05.{json,md}`、`boundary_retest_c05_raw.json`、`boundary_retest_c05.log`。
- 最终汇总见 `data/reports/motivation_v2/etests/ASK-20261220-02_final_report.md`：全链条（E1/E2/E3/方案4三词/全量106/边界饱和复测）均未达 Q2-A 阈值；106 保持 draft、T5/T7/T9 仍 blocked，待人类裁决产品退路。

## 追加：ranks 11–30 饱和档扫测（c=0.5，R_inj=1，完成）

- 20 词 ×30 prompt×1=600 注入+600 裁判，2725.5 s；**`pass=false`、`accepted=[]`（0/20）**；硬约束全过（parse 16/600=2.67%）；max |Δ|=0.5862（pity decision 10/30），全部 <1.0 且同向 ≤10/30。
- 产物：`data/reports/motivation_v2/etests/full106/ranks11_30_c05.{json,md}`、`ranks11_30_c05_raw.json`、`ranks11_30_c05.log`。至此 top30 边界词（top10 c=0.5 R_inj=2 + ranks11–30 c=0.5 R_inj=1）饱和档全部 0 通过。
