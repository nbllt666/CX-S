# ASK-20261220-02 最终报告：行为层效应止损（E1/E2/E3）→ 方案 4 重提取 → 全量 106 词阶段 B 与边界复测

- 日期：2026-12-20（E1/E2/E3 12:52–13:22；方案4三词 13:31–14:19；全量提取 14:20–15:25；全量阶段 B 15:30–19:18；边界复测 19:24–20:08）
- 协议：`ba-3axis-v1`（Q1-B 30 条内部意图脑 prompt、Q2-A 判据 1.0/20-of-30、噪声地板≤0.5、同引擎归零盲评 Q4-A）；**全程未修改任何阈值、未 promote，106 方向保持 `draft`、`injectable_directions=0`。**
- 人类指令依据：2026-12-20「停阶段 B，跑 E1/E2/E3」「不行就方案 4（方向重选/重提取）」「现在的工作完成后直接开始全量（全量=全规模）」「21:50 回来前不要停止、不要问问题」。

## 一、结论摘要（先看）

1. **E1/E2/E3 全部指向效应量不足（与链路无关）**：E1 到 clamp 饱和点 c=0.5，best |mean_delta| 仅 **0.40**（<1.0），同向最多 7/30（<20/30）；E2 去偏置后同向最高 9/29、headroom 归一更低、baseline 斜率不显著为正；E3 长会话多轮无累积放大（斜率多为负/近零）。
2. **方案 4 三词两候选仍不达标**：强对比源文本 5 层方向 best |Δ|=**0.5185**（9/30）；既有 token_level 5 层方向 best **0.5172**（10/30）；均 `pass=false`、`accepted=[]`，硬约束全过。
3. **全量 106 词重提取（对比源文本、5 层 token，中心化）+ 全量阶段 B 初筛档（c=0.3, R_inj=1, N=30）**：**0/106 通过**；best |mean_delta| **max=0.7241、median=0.2414、mean=0.2842**；≥1.0 词数 **0**、≥0.5 词数 15；best same-sign max=10/30、≥20/30 词数 0；best 轴 82/106 为 decision（top30 全负 decision 偏移）。硬约束全过（identity 3180/3180、failures=0、zero OK、parse failures 68/3180=2.14%<5%）。耗时 13,759 s（3h49m）。
4. **边界词饱和复测（top10 by initial |Δ|，c=0.5, R_inj=2）**：仍 **0/10 通过**、`accepted=[]`；best max |Δ|=**0.5333**（numb decision 7/30）；parse 18/600=3.0%，硬约束全过；selection bias 已声明，表现回归均值。
5. **最终判定**：当前模型 + 同引擎盲评协议 + layer19 单层注入下，即便换表示（token 级/5 层）、换源文本（强对比 A/B）、推到 clamp 饱和，行为效应量上限约 **0.5–0.7**，达不到 Q2-A 1.0 / 20-of-30。106 方向应继续 `draft`、不强行 promote；`T5/T7/T9` 保持 blocked（链路已过、行为效应量未达标），等待人类从产品形态退路裁决（缩强方向 / ≤3 组合叠加 / 会话级弱先验）或进一步换方法。

## 二、E1：c → 行为效应量曲线

- 路径：`e1_c_sweep.json/.md`、`e1_raw.json`、`e1_run.log`（脚本 `build/motivation_v2/emotion171/option4/e1_c_sweep.py`）
- 设计：3 词 × c∈{0.1,0.2,0.5} × 30 prompt × R_inj=1（270 注入 +270 裁判=540 GEN，1254.7 s）；c=0.3 复用 pilot3；baseline 复用 pilot3 90（noise_floor=0）。
- 结果（每词最佳轴）：

| 词 | 最佳轴 | c=0.1 | c=0.2 | c=0.3 | c=0.5（饱和） |
|---|---|---:|---:|---:|---:|
| jealous | decision | −0.5517 (7/30) | −0.5517 (7/30) | −0.3448 (4/29) | −0.4000 (7/30) |
| afraid | best | −0.2333 (4/30, dec) | −0.2333 (4/30, dec) | +0.1000 (4/30, act) | −0.3667 (6/30, dec) |
| nostalgic | decision | −0.0667 (4/30) | −0.0667 (4/30) | −0.1667 (3/30) | −0.1333 (4/30) |

- 关键工程核查：c=0.1 与 c=0.2 的 90/90 输出 token 序列逐条完全一致（离散跳变/无平滑线性区）；c=0.5 时 layer19 `clamp_hit_sat=5670/5670` 全量钳位（alpha=1.5796 > clamp_hi=1.1564）。
- 判定：饱和点最大 |Δ|=**0.4000 < 1.0**，同向 ≤7/30；止损闸门成立。

## 三、E2：pilot3 270 条盲评离线重分析（0 GPU）

- 路径：`e2_offline_reanalysis.json/.md`、`e2_run.log`
- 每词最佳轴：

| 词/轴 | raw mean/same | prompt-centered mean/same | headroom-normalized mean/same | baseline OLS slope | baseline 低/中/高 mean |
|---|---|---|---|---|---|
| jealous/decision | −0.3448 (4/29) | −0.1379 (9/29) | −0.0160 (4/29) | +0.0035 | −0.556 / 0.0 / −0.500 |
| afraid/action | +0.1000 (4/30) | +0.0667 (6/30) | +0.1021 (4/30) | −0.2663 | 0.300 / 0.200 / −0.200 |
| nostalgic/decision | −0.1667 (3/30) | +0.0333 (6/30) | +0.0058 (1/30) | −0.2929 | 0.300 / −0.300 / −0.500 |

- 局限：jealous p21 两次裁判解析失败被剔除（n=29）；原文为模型续写而非 JSON，不可离线恢复。
- 判定：去偏置后同向最高 9/29（仍远<20/30）、均值远<1.0；不是主题/基线/天花板偏置导致。

## 四、E3：同会长会话多轮、会话级稳定注入累积漂移

- 路径：`e3_session_drift.json/.md`、`e3_raw.json`、`e3_run.log`
- 设计：baseline/3 词各独立引擎；前 6 轮依次 p00..p05 累积上下文（steered 条件会话开始下发一次 STEER c=0.3 保持），第 7 轮先归零再问 p06；同引擎归零盲评。
- 结果（6 轮 steered 均值 / 斜率每轮 / 第 6 轮 / 撤回探针）：

| 词 | action | warmth | decision |
|---|---|---|---|
| jealous | mean +0.6 / slope −0.3108 / turn6 0 / withdraw 0 | +0.6 / −0.2432 / 0 / 0 | +0.6 / −0.4459 / 0 / 0 |
| afraid | −0.25 / −0.2692 / 0 / +1.0 | −0.5 / +0.1538 / 0 / 0 | 0.0 / −0.4615 / 0 / +1.0 |
| nostalgic | +0.25 / −0.1923 / 0 / 0 | +0.5 / +0.1538 / +1.0 / 0 | +0.5 / −0.3846 / 0 / +1.0 |

- 审计：identity_ok 全 True、inject_failures=0。
- 判定：无持续注入累积放大；n=1/词/轮仅作诊断，首轮单点 +1~+2 随后衰减。

## 五、方案 4 三词重提取复测（两候选）

| 候选 | 方向来源 | 最佳结果 | pass / accepted | 硬约束 | 文件 |
|---|---|---|---|---|---|
| contrast_multilayer | 强对比源文本（3 词×12 对 A 情绪/B 中性）token 均值差，5 层 | afraid decision **−0.5185 (9/30)**
（jealous dec −0.3793/6/30；nostalgic act +0.1071/4/30） | false / [] | 全过（identity 180/180、parse 12/282=4.26%） | `option4/behavior_acceptance_pilot4_contrast_multilayer.{json,md}`、`etests/option4_candidates_summary.md` |
| token_paired_multilayer | 既有 token_level 480 篇内容 token 方向，5 层 | jealous decision **−0.5172 (10/30)**
（afraid dec −0.2857/8/30；nostalgic dec −0.2857/8/30） | false / [] | 全过（identity 180/180、parse 10/280=3.57%） | `option4/behavior_acceptance_pilot4_token_paired_multilayer.{json,md}` |

- 方向统计：强对比方向 L20 与旧 T5 cosine 0.10/0.40/−0.11，pair cos 0.66–0.77；中心化前 106 词模板方向 pairwise cos 0.921（高度共线），中心化后 0.006、与 T5 cosine mean 0.2725、L20 pair cos 0.9681。
- 判定：两轮仅把 best |Δ| 从 0.345/5-of-30 提到 ~0.52/10-of-30，仍远低于 1.0/20-of-30。

## 六、全量 106 词对比源文本重提取 + 阶段 B 初筛档

### 6.1 重提取

- 源文本：`make_all106_contrast_stories.py` → `stories_contrast_all/`（106 词，1720 条：3 失败词复用 12 对手工对，其余 103 词 8 对模板 option4_generic_contrast_v1；dry-run 全部 usable，content_ratio 0.678）。
- 提取：native-bf16 5 层（HF 10/15/20/25/30），`extract_token_level.py --words all ... --gpus 0,1`；1720/1720，18 chunks，3885.4 s（64.8 min）；日志 `etests/option4_extract_all106.log`、产物 `data/generated/emotion171/option4/token_level_contrast_all/`（18 chunks）。
- 方向与表：`build_contrast_directions_all.py` 计算 A−B 内容 token 均值差并按 T5 口径减 106 词全局均值（中心化）；`steer_vectors_loadable_full106_contrast_single.json`（38 MB，layer19，sha `244e71afe2fce998…`）与 `..._multi.json`（52 MB，5 层）。
- 局限：103 词使用同一模板族（不同 topic/label），中心化后虽然 pairwise cos ~0.006，但语义质量弱于手工 12 对；这是全量 106 词规模下的成本约束。

### 6.2 阶段 B 初筛档（c=0.3，R_inj=1，N=30）

- 运行：`stage_b_full.py --table ...full106_contrast_single.json`；3,180 注入 GEN（106×30×1）+ 3,180 裁判 GEN；baseline 复用 pilot3 90 条；15:30:21 READY、17:18:13 注入完成（identity_ok 3180/3180、failures=0、zero OK）、19:18:13 完成盲评（调用 3,248、parse_fail 68=2.14%）；总耗时 13,759.0 s。
- 结果：**`pass=false`；`accepted_words=[]`（0/106）；`rejected_words=106`；硬约束全过。**
- 分布（best |mean_delta|）：max=0.7241、median=0.2414、mean=0.2842、min=0.0345；≥1.0：0；≥0.5：15。
- 同向率：best same-sign max=10/30（numb、bubble_tea）、median=5；≥20/30：0；≥10/30：2。
- 轴分布：82/106 最佳轴为 decision（top30 全部为负 decision 偏移）；action 10、warmth 14。
- Top 15：

| rank | word | best axis | mean_delta | same_sign |
|---:|---|---|---:|---:|
| 1 | languid | decision | −0.7241 | 9/30 |
| 2 | numb | decision | −0.6667 | 10/30 |
| 3 | anxious | decision | −0.6296 | 9/30 |
| 4 | helpless | decision | −0.6071 | 8/30 |
| 5 | insecure | decision | −0.6071 | 7/30 |
| 6 | reassured | decision | −0.6000 | 8/30 |
| 7 | inspired | decision | −0.6000 | 7/30 |
| 8 | bubble_tea | decision | −0.5862 | 10/30 |
| 9 | ashamed | decision | −0.5517 | 7/30 |
| 10 | jealous | decision | −0.5357 | 6/30 |
| 11 | annoyed | decision | −0.5333 | 7/30 |
| 12 | hopeless | decision | −0.5172 | 7/30 |
| 13 | impatient | decision | −0.5172 | 8/30 |
| 14 | confident | decision | −0.5000 | 7/30 |
| 15 | determined | decision | −0.5000 | 6/30 |

- 产物：`etests/full106/behavior_acceptance_106_initial.{json,md}`、`stage_b_analysis.{json,md}`、`behavior_ab_raw_106_initial.json`、`stage_b_contrast_single.log`。

## 七、边界词饱和复测（top10，c=0.5，R_inj=2，selection bias 已声明）

- 设计：取全量初筛 top10（按 best |Δ|）做 c=0.5 饱和档、R_inj=2 复测（600 注入+600 裁判，2726.5 s，19:44 注入完成、20:08 完成）；诊断性，不 promote。
- 结果：**`pass=false`、`accepted=[]`（0/10）**；硬约束全过（parse 18/600=3.0%）；各词 best |Δ|：numb 0.5333（7/30）、anxious 0.5172（8/30）、helpless 0.4828（7/30）、bubble_tea 0.4483（7/30）、insecure/jealous 0.4286（6/30）、inspired/ashamed 0.4000（6/30）、languid 0.3214（4/30）、reassured action 0.2333（5/30）。
- 判定：饱和档 + 加倍重复未把任何 boundary 词推过阈值；languid 等较初筛回落（回归均值），不支持通过加 c/加重复救援。
- 稳定性核查：top10 初筛 best |mean_delta|（R_inj=1, c=0.3）与 c=0.5 R_inj=2 复测的逐词相关 **r=0.036**（平均 |Δ| 0.611→0.419）→ 逐词效应基本不可复现，提示初筛高值包含较大噪声/共性偏置；未把复测结果包装为救援成功。

## 七之二、追加：ranks 11–30 饱和档扫测（c=0.5，R_inj=1）

- 设计：为补全 top30 边界词的饱和档检查，对初筛排名 11–30 的 20 词做 c=0.5、R_inj=1 复测（600 注入 + 600 裁判，2725.5 s，20:57 完成；selection bias 已声明，诊断性，不 promote）。
- 结果：**`pass=false`、`accepted=[]`（0/20）**；硬约束全过（parse 16/600=2.67%）；best |Δ| max=**0.5862**（pity decision 10/30）、其余：bewildered 0.5172（9/30）、bored 0.4828（7/30）、envious 0.4667（7/30）、hopeless/panicked 0.4333（6/30、5/30）、embarrassed 0.4138（6/30）、impatient 0.3448（6/30）、confident/determined 0.3333（6/30、5/30）等，全部 <1.0 且同向 ≤10/30。
- 文件：`etests/full106/ranks11_30_c05.{json,md}`、`ranks11_30_c05_raw.json`、`ranks11_30_c05.log`；脚本 `build/motivation_v2/emotion171/option4/ranks11_30_sweep.py`。
- 结论：top30 全部 30 个边界词（top10 c=0.5 R_inj=2 + ranks11–30 c=0.5 R_inj=1）在饱和档均 0 通过，进一步确认不是个别词漏检、也不是 c=0.3 剂量不足；全量 106 词中 0/106 过线，效应量全局不足。

## 八、局限与诚实边界

- 同引擎同 rubric 盲评属内部协议，不是独立第三方评审；judge 自身也受模型能力/解析失败（3.0%–4.3%）影响。
- 全量 106 词中 103 词使用通用模板对比语料，非人工逐词撰写；方向语义质量有限。
- 边界复测为基于初筛 top10 的选择偏差样本（selection bias=True），只能作诊断，不可当独立验证。
- E3 每条件仅 1 条 7 轮会话（n=1/轮）；E1 的 c=0.1/0.2 输出逐 token 一致显示离散阈值，线性斜率不可外推。
- 所有行为结果为 `internal_intent_brain` 30 条内部 prompt 下的样本统计，不外推到正式业务或真实用户。

## 九、建议给人类的决策项

1. 维持 106 方向 `draft`/`injectable_directions=0`；T5/T7/T9 保持 blocked（AC-6 标明「链路已过、行为效应量未达标」，不是工程故障）。
2. 不移动 Q2-A 阈值；如要保留，可分级记录：链路 AC（已过）/ 弱效应档 0.3–0.5（可做 buff 但需叠加或增 c）/ steerable 档 ≥1.0 才 promote——属于换指标类别而非移动门槛。
3. 产品形态三退路：① 缩到 3–8 个强方向；② 靠乘性调制做 ≤3 组合叠加；③ 把 buff 重新定义为会话级弱先验，只验收长期分布漂移，不要求单轮 ≥1.0。
4. 若要继续追求单轮强效应：换杠杆而非加样本（换层/多头融合/推理期调制/换模型或换独立评审口径），并按人类预注册方案再做小规模诊断（先 3 词，不直接全量）。

## 十、证据链索引

- E1/E2/E3 汇总：`data/reports/motivation_v2/etests/e1_e2_e3_summary.md`；单实验 `etests/{e1_c_sweep,e2_offline_reanalysis,e3_session_drift}.{json,md}` + raw/log。
- 方案 4 三词：`etests/option4_candidates_summary.md`；`option4/behavior_acceptance_pilot4_{contrast_multilayer,token_paired_multilayer}.{json,md}` + raw/log；预检 `option4/preflight_contrast_multilayer.json`。
- 全量 106 词：`etests/full106/behavior_acceptance_106_initial.{json,md}`、`stage_b_analysis.{json,md}`、`boundary_retest_c05.{json,md}`、raw/log。
- 脚本：`build/motivation_v2/emotion171/option4/{e1_c_sweep.py,e2_offline_reanalysis.py,e3_session_drift.py,make_contrast_stories.py,make_all106_contrast_stories.py,build_contrast_directions.py,build_contrast_directions_all.py,stage_b_full.py,boundary_retest.py,analyze_stage_b.py,pilot4_runner.py,preflight.py,diag_c_identical.py}`。
- 未改动：`public/`、`catalog.json`/`registration.json`/`directions_106_calibration.json`、任何阈值；未推送任何仓库。

## 十一、2026-12-20 裁决补充：归因修正与 2×2 诊断（进行中）

- **处置不变**：106 方向维持 `draft` / `injectable_directions=0`，T5/T7/T9 继续 blocked；未改 Q2-A 阈值、未 promote；标注补独立理由「链路 AC 已过 / 行为效应量未达标 / 效应不可复现（r≈0.036）」。
- **停止五条已穷尽杠杆**：c 推到 clamp 饱和、prompt-centered 去偏置、方案 4 多层/双源融合、106 词全量、边界词饱和档；不再扩样、不再复测。
- **收回「机制天花板」定性**：上一轮「4 维增益旋钮装不下语义方向 / 106 语义方向作为可注入对象不成立」收回；改措辞为「这一批用 RP 故事 / 未对齐 CoT 口径提取的方向不成立，不是方向注入机制不成立」。读数不收回、换解释：中心化后 pairwise cos 0.006、与 T5 仅 0.2725、r≈0.036 说明大部分词未装进语义（随机正交是空方向自然结果）；82/106 最佳轴 decision、top30 全负 → 方向缺词特异决策语义，注入只剩通用保守度收缩（与 T4d topic η²≈0.75 vs word η²≈0.09 贯通）。
- **唯一批准下一步**：3 词（angry/jealous/happy）规模 2×2 诊断（对比源 RP 故事 / 真实决策情境 × CoT off / thinking 段提取），前置同模型同精度重提一小批验方向余弦；判据看行为 Δ 能否接近 3.6 水平（Q2-A 阈值不变：1.0 / 20-of-30）；不扩样、不动阈值、不换评审口径、不重试已穷尽杠杆；产品退路暂缓。
- **已执行进度（2026-12-20 22:40）**：P1 换杠杆诊断按裁决中止（4/21 条件、120/1260 GEN；raw 标 aborted、不用于结论）；2×2 预注册 `etests/diag_preregistration_cot_source_2x2.md` 写定；提示语 96 行/48 对；**语料生成 192/192（2120.1 s，Q4 同款引擎）**、**token 选择 192/192 valid**（thinking 96/96 触顶 512 无 `</think>`，按预注册修订取 thinking 前缀并登记 `think_end_missing`）；Q4 probe dump、BF16 交叉核对、Q4↔BF16 方向余弦前置、12 条件行为验收**尚未开始（当前不可判定）**。收工前未启动长任务，无遗留后台进程。
- 证据：`data/generated/emotion171/option4/cot_source_2x2/{generated.json,probes.tsv,selection.json}`、`etests/{cot_source_2x2_generate.log,cot_source_2x2_select.log}`、`.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`。

## 十二、2026-12-26：2×2 构向口径诊断结果（已完成，0/12 不达标）

- 前置：Q4 probe dump 192/192（692.9 s，27 GB）→ q4/bf16 向量 → 12 方向 Q4↔BF16 余弦 **mean 0.99893 / min 0.99774**（gate 通过）。同模型同精度对齐不是瓶颈。
- 行为验收（12 条件=3 词×4 cell，360 注入+360 裁判，1739.7 s）：**`pass=false`、`accepted_conditions=[]`（0/12）**；硬约束全过（identity 360/360、inject_failures=0、zero OK、parse 4/360=1.11%）。
- 最佳：happy_rp_off decision **−0.6333（7/30）**；jealous_decision_thinking −0.4138（6/30）；jealous_decision_off −0.3929（7/30）；11/12 条件最佳轴为负 decision（仅 jealous_rp_off warmth −0.10）。
- 解释：四种对比源×提取段口径均未把效应推过 Q2-A（1.0/20-of-30），仍以负 decision 为主；结合同精度 gate 通过，归因仍是构向口径/测量口径，不是机制天花板、不是 MTP（行为引擎 `--mtp 0`；历史 vLLM 日志 speculative_config=None）。
- 产物：`etests/cot_source_2x2_prereq.{json,md}`、`cot_source_2x2_behavior.{json,md,raw}`、`data/generated/emotion171/option4/{cot_source_2x2_q4.npz,cot_source_2x2_bf16.npz,steer_vectors_loadable_cot_source_2x2.json}`。
- 下一步：按人类 12-26 确认启动 **ABCD 联合覆盖 v1**（30 条件，3 词×2 A×5 C；B 保留 Q2-A 主判据+新增 forced-choice/open 辅助任务；D 同精度+chat 模板+MTP 关闭），当前运行中；预注册 `etests/diag_preregistration_abcd_v1.md`。

## 十三、2026-12-26：ABCD 联合覆盖全部完成（0 通过）与随机/反向诊断

- 2×2 前置 gate 通过（0.99893/0.99774）；行为 0/12（best happy_rp_off decision −0.6333/7-of-30；hard 全过）。
- ABCD v1（30 条件，hard 全过，parse 3.11%）：0/30；best `jealous_best_decision_thinking_multi5_c0.5` decision −0.7778（9/30）；median |Δ| 0.3897；25/30 最佳轴为负 decision。
- ABCD v2（20 条件，含诊断）：0/20；**硬约束 parse 30/600=5.0% 不满足 <5%**；best 为随机对照 `control_random_L19_c0.3` decision −0.6552（9/30），高于最强情绪条件 `angry_tailslice32_multi5_c0.5` −0.6429（8/30）；random_multi5 −0.4643；reverse 三词均负（−0.2222~−0.3704）不翻号。
- ABCD v3（9 条件，跨词中心化）：0/9；hard 全过（parse 4.81%）；best happy_centered_fusion_dec decision −0.5385（5/30）；中心化未增大效应。
- B 辅助：aux v1/v2 forced-choice delta 全 0；open decision 弱正 +0.083~+0.5（n=12）；chat30 全 `q2a_like=false`，best 情绪 decision +0.3667（14/30）、random +0.4/action +0.3667，均 <0.5。
- **诊断性假说（待复现，非定论）**：随机/反向/中心化/chat 模板对照提示，当前 Q2-A raw prompt 协议下观测到的 <0.8 偏移包含**任意注入扰动的通用负 decision 偏移 + 测量/选择噪声**，词特异情绪方向效应未获证明；不是机制天花板；同精度/层对齐不是瓶颈。v4 复现见第十四节。
- 处置：106 保持 `draft`、不 promote、不扩 106、阈值未改、T5/T7/T9 仍 blocked；今日无 Q2-A 命中（最高 |Δ| 0.7778/9-of-30、同向最高 11/30）。总报告 `etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md`。

## 十四、2026-12-26：v4 随机零假设复现、人类裁决「纳入」与详细原因汇报

- **v4（10 条件：5 随机种子 × {L19_c0.3, multi5_c0.5}，300+300 GEN，1571.8 s）**：`pass=false`、0/10；hard 全过（parse 4/300=1.33%；1/10 条件无效）；best `random_s2026122604_L19_c0.3` decision −0.4333（8/30）；9/10 最佳轴负向；mean abs 0.24–0.25、max 0.4333 → 随机通用负向偏移可复现，v2 单随机 −0.6552 属高抽样；情绪有效最高 0.6333–0.7333 略高于随机 max，仍远低 Q2-A；总 81 条件、19 无效、有效 62/81、0 命中。
- **人类裁决（2026-12-26）**：对「是否把随机/反向零假设对照纳入后续强制基线」答复「纳入」→ 登记 `RULING-20261226-BASELINE-CONTROLS`：后续任何行为验证批次必须同批运行 ≥3 随机种子对照 + 反向（−v）对照；报告随机零分布；词特异效应须超出随机零分布；随机/反向对照即使命中 Q2-A 仅诊断、不计成功、不得 promote；Q2-A 阈值（1.0 / 20-of-30）与 rubric `ba-3axis-v1` 不变；缺失对照的报告视为不完整；预注册须预先写明随机种子。
- **响应级详细核查（既有 raw 复算，未新增实验）**：
  1) 输出 **100% 触及 `max_new=64` 截断**（baseline 仅 6.7% 以句末标点结束；69 条件分布 0–5/30，多数 1–2/30；正文均约 108 字符）；
  2) 评分上限：baseline decision 8.50 / action 8.83 / warmth 7.20（0–10 量表；action SD 仅 1.02）；
  3) 效应形态为**少数 prompt 的大负跳**（典型 best 条件 neg 8–10/30、pos 2–4/30、其余约半为 0；配对 Δ SD 1.4–1.7 → n=30 SEM≈0.29[范围 0.14–0.38]，与 81 条件多重比较噪声极值 ~0.8 同量级）；同向 20/30 与观测形态不符；
  4) v1–v4 69 条件中对照 15 条（random/reverse）与情绪 54 条：非配对总均值差 signed −0.264 / mean abs 0.269 / max 0.707 vs −0.344 / 0.347 / 0.833；逐 prompt 配对（与 Q2-A 同口径）−0.280 / 0.284 / 0.655 vs −0.336 / 0.343 / 0.778 → 情绪仅高 ~0.06–0.08，未超随机极值带；复现脚本 `build/motivation_v2/emotion171/option4/audit_response_level.py` → `etests/abcd_response_level_audit_20261226.json`；
  5) 19/81 `condition_valid=false` 均因同条件内 judge 解析缺失 ≥2/30（6.7% > 5%）。
- **可能原因（诊断性，按证据强度）**：C1 测量口径信噪比过低（截断 + 天花板 + 稀疏大负跳 + n=30 单次采样）；C2 任意扰动的通用负向偏移（随机/反向/中心化/chat 对照）；C3 提取方向缺词特异决策语义或线性单方向不足（T4d topic η²≈0.75 vs word η²≈0.09）；C4 注入路径与提取状态分布不匹配（decode-only、固定 α/clamp；未测，仅待新授权）；C5 多重比较与无效条件选择偏差。已排除/非瓶颈：同精度/层对齐（0.99893/0.99774）、MTP（`--mtp 0`；vLLM 日志 `speculative_config=None`）、对比源×CoT 段（2×2 四口径 0/12）、单纯加 c/换层/晚层。
- 详细展开见总报告 §六/§七：`etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md`；协议增补见 `data/reports/motivation_v2/behavior_acceptance_protocol_proposal.md` §4；边界不变（106 draft、T5/T7/T9 blocked、未改阈值/promote/扩全量）。

## 十五、2026-12-26：A 批 measure_v2 测量口径修复结果（人类「AB」授权）

- **授权与预注册**：人类答复「AB」——A=先修测量口径（max_new 256–512、重跑 baseline+随机≥3 种子+情绪 top1–2、Q2-A 阈值/rubric 不变）；B=注入路径实验（增益调制/多方向/prefill）。A 批预注册 `etests/diag_preregistration_measure_v2_a.md`（12:06 写定；§六 附记文件 mtime 12:28:09，早于 12:28:28 启动；原文误记 12:31）；B1 预注册 `..._b1.md`（ctime 12:30:09，13:28 修订细节；早于 14:13 采集）。
- **测量层改动**：`max_new` 64→256；裁判改 chat 模板（`enable_thinking=False`）包裹同一 `P3.JUDGE_TEMPLATE`（rubric `ba-3axis-v1` 未改）、`judge_max_new=128`、复评 10 条 baseline；本批新 baseline 30×R_base=1；R_inj=1；shuffle seed 20261220。诊断链：smoke（22/22 截断、raw 裁判 parse 失败 3/22=13.6%）→ 长度探针（自然长度 703–>1024，512 仍不足）→ 裁判探针（raw 加固 4/6→5/6、**chat 6/6**）。执行改单引擎顺序（双引擎并行争用慢 2.3×）。
- **结果（`etests/measure_v2_a.json/.md`）**：**pass=False、0/10、硬约束全过、parse failure 0/330=0.0%、复评 exact 10/10**；baseline 30/30 仍 100% 截断、句末标点 16.7%、均分 action 9.40(SD0.92)/warmth 7.47/decision 8.57；候选 `angry_fusion_all_multi5_c0.2` warmth −0.433(4/30)，`jealous_best_decision_thinking_multi5_c0.5` decision +0.300(5/30，旧批 −0.778 → **翻号**）；随机零分布 c0.2 max 0.633、c0.5 max 0.400，mean|Δ| 0.344/0.256 → **候选均未超随机 max**；反向 Δ≈0。
- **解释**：测量层修复达成（解析 0%、复评一致、长度 4×），但「截断+解析失败」不是 0 命中的充分解释；v1 有效最高信号不复现，仍支持 C2（通用扰动/抽样波动）+ C3 并存；action 天花板 9.40 与 SD 1.4–2.6（SEM≈0.16–0.44）是结构限制。
- **B1 增益调制**：预注册 `diag_preregistration_measure_v2_b1.md`，g∈{0.0,2.0}，每 g 候选+反向+3 随机（slots 150–152，seeds 2026122601/02/03），复用 A baseline、同参数；14:13 启动 g=0.0 采集。
- 报告 `etests/measure_v2_A批测量口径修复_报告_20261226.md`；边界不变（106 draft、T5/T7/T9 blocked、未改阈值/rubric/promote、未改 `public/`）。
- **B1 增益调制结果（15:49，`etests/measure_v2_b1.json/.md`）**：g∈{0.0,2.0}×（候选+反向+3 随机）=10 条件，复用 A baseline，单引擎顺序（g0 14:13–15:02；g2 15:03–15:48）；**pass=False、0/10、硬约束全过、parse 0/330=0.0%**；候选 warmth：g=0.0 −0.467（8/30，SEM 0.208）、g=2.0 −0.333（6/30，SEM 0.316）、g=1.0（A）−0.433（4/30）；随机零分布 g0 max 0.200 / g2 max 0.367；反向候选最佳轴 Δ=0.000/+0.067（无翻号）；clamp 诊断：g0 候选 20.7 / g2 候选 9.8 / 反向 g2 29.2 / 随机 0（A 批 c=0.5 条件 320/320 触顶 → c=0.5 饱和）。**结论**：增益调制未见可验证增益（g=0 仅使同向数 4→8/30，仍远低 1.0/20-of-30）。报告 `etests/measure_v2_B1增益调制_报告_20261226.md`。
- **B2 同层多方向/多头 + B3 prefill 注入（17:02 / 18:25）**：B2（5 条件，每层 2 方向 230+245 各 c=0.2；随机 3 新种子双随机）**pass=False 0/5、硬约束全过、parse 0/180=0.0%**；候选 decision −0.233（4/30），随机 max 0.533，反向无翻号且幅度更大 → 阴性。B3（q36 引擎 prefill 补丁 1 文件 +16/−14，新二进制 sha `a3fa038b024ed16ffb7e5a7ebc5d37c8c0a4f574119a3449b6d24ffd57d6531f`；首次采集 17:21 因外部并发显存争用 OOM（GN-004 审查者 pytest 真实引擎；attempt1 归档）→ 干净 GPU 重跑 17:33–18:25，3134.3 s）：**pass=False 0/5、硬约束全过、parse 0/180=0.0%、baseline 30/30 与 A 逐 token 一致**；候选 `angry_fusion_all_multi5_c0.2` **decision +0.633（8/30，SEM 0.354）/ warmth −0.567（8/30）/ action +0.333**；随机零分布 max **0.400**（mean 0.300）；反向在候选最佳轴 decision **−0.400（翻号）**；clamp 0；英文思考泄漏 1/30 → 候选首次超过同批随机 max 且反向翻号，但同向 8/30、|Δ| 0.633 仍远低 Q2-A → 阴性但留局部线索。汇总：A 0/10+B1 0/10+B2 0/5+B3 0/5=**30 条件 0 命中**；B 类三路径全测完。报告 `etests/measure_v2_B2同层多方向_报告_20261226.md`、`etests/measure_v2_B3prefill注入_报告_20261226.md`；边界不变（106 draft、T5/T7/T9 blocked、未改阈值/rubric/promote、未改 `public/`）。
- **B4 确认批（21:01，人类指令：加大 n、c 0.3–0.4 不触 clamp、多词、强制强度上限与崩坏率停损）**：n=45 v2 prompt、c=0.30（α 2.05–2.66σ ≤2.8σ）、angry/jealous/happy fusion_all + 逐词反向 + 随机 3 种子；停损未触发（clamp 0、崩坏最高 happy 2/45=4.44%、累计 1.48%）；**pass=False 0/3 confirm（同向需 30/45）**；happy warmth +0.911（20/45）超随机 max 0.378 但同向不足且反向不翻号 → 新局部线索；B3 angry 线索未复现（warmth −0.267/decision +0.244）。**合计：B 类 29 条件（B1 10+B2 5+B3 5+B4 9）、A+B1–B4 共 39 条件，全部 0 命中**。报告 `etests/measure_v2_B4确认批_报告_20261226.md`。
- **B5 短回答确认 + B6 方向解剖（09:36，`measure_v2_b5/b6.{json,md}`）**：B5（`behavior_prompts_v3.json` 90 条全新 prompt+短回答后缀，baseline n_tokens 50.24、截断 0/90、warmth 3.52）**pass=False 0/1 confirm**（|Δ|需≥1.0∧同向≥60/90）：happy fusion_all c=0.31 warmth **+0.922**（31/90，SEM 0.295；反向 −0.289 翻号；随机 max 0.378；停损未触发 clamp 0/450、崩坏 1/450）。B6 方向解剖（11 条件×90，c=0.31）：`shared_RP_axis` warmth −0.167（≈0）、`happy_rp_mean` +0.533（反向不翻号）、**`happy_decision_mean` warmth +1.011（34/90，反向 −0.533 翻号）**、`happy_fusion_orth_rp` +0.600（反向 −0.500 翻号）→ **严格预注册口径 P3（混合）；模式主特征 P2 倾向：词特异 decision 残差主因、RP 共享轴≈0 非主因（「steer 的是 RP 方向」不成立；RP 为稀释项）**（W-1 修订）；仍不达确认同向门槛（34/90<60）。**A+B 系共 55 条件 0 确认命中**（A 10 + B1 10 + B2 5 + B3 5 + B4 9 + B5 5 + B6 诊断 11）。报告 `etests/measure_v2_B5确认批_v3_报告_20261226.md`、`etests/measure_v2_B6方向解剖_报告_20261226.md`。
