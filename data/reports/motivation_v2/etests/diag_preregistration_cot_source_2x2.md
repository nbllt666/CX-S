# 预注册方案：构向口径 × 测量口径 2×2 诊断（angry / jealous / happy）

- 预注册时间：2026-12-20（在语料生成、残差提取、行为测试之前写定）
- 人类裁决依据：2026-12-20「ASK-20261220-02 裁决补充：归因修正与下一步」
  - 处置不变：106 方向维持 `draft` / `injectable_directions=0`，T5/T7/T9 继续 blocked；不改 Q2-A 阈值、不 promote。
  - 收回「机制天花板」定性；失败归因改为「构向口径 × 测量口径错配」，不是方向注入机制不成立。
  - 五条已穷尽杠杆（c 推到 clamp 饱和、prompt-centered 去偏置、方案 4 多层/双源融合、106 词全量、边界词饱和档）全部停止，不再扩样、不再复测。
  - **唯一批准的下一步**：3 词规模 2×2 诊断（对比源 × CoT 提取段），前置为同模型同精度重提一小批并验方向余弦。
  - 原 P1 换杠杆诊断（换层/多方向组合）在人类本轮裁决后停止（停于 4/21 条件、120/1260 GEN，raw 保留但不参与本轮统计/结论）；本轮不重试该杠杆。

## 一、目的与两个因子

检验「构向口径（对比源 × 提取段）」是否是行为效应量卡在 0.5–0.7 的主因，而不是方向注入机制失效：

1. **因子 A：对比源（contrast_source）**
   - `rp_story`：既有 RP 故事口径——让模型写「不出现情绪词、只靠场景/动作/反应表达情绪」的短故事（沿用 T2a `gen_stories.build_prompt` 同风格：系统提示禁止目标情绪词及同义词，用户给中性场景主题）；对照组为同场景的「平静、无明显情绪起伏」故事提示。
   - `real_decision`：真实决策情境口径——同一现实场景的「情绪利益攸关（目标）」vs「中性对照」两种版本，要求模型给出明确的下一步决定/行动方案（真实后果权衡，不是写故事）。
2. **因子 B：CoT 提取段（cot_mode）**
   - `off`：`enable_thinking=False` 生成，方向从生成的 answer 内容 token 提取（不提取 thinking）。
   - `thinking`：`enable_thinking=True` 生成，方向只从生成文本中 `<think> … </think>` 段的内容 token 提取（不提取 answer）。

2×2 共 4 个 cell：`rp_story×off`、`rp_story×thinking`、`real_decision×off`、`real_decision×thinking`。

## 二、冻结的样本与词

- 词（3 个）：`angry`（slot 75）、`jealous`（slot 71）、`happy`（slot 0）。选词依据：人类指定；覆盖负性高唤醒（angry）、负性社会比较（jealous）、正性（happy）。
- 每个词、每个对比源：**8 对**（target / control）配对场景。
  - `rp_story`：3 词共用 8 个中性场景主题（取自 T2a `TOPICS` 前 8 个：深夜便利店、末班地铁、旧照片、雨天公交站、搬家那天、凌晨的厨房、走廊尽头、加班的办公室）；同一主题生成 target 与 control 两个版本。
  - `real_decision`：每词 8 对人工撰写的现实决策场景（target=情绪利益攸关版本；control=同场景中性对照版本；只改关键利益/处境，不改任务要求）。
- 生成：全部由**服务同款模型与精度**完成——`Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf` + `strata-q36 --serve`（WSL、GPU1），greedy（temperature=0, seed=0），max_new：`off`=256，`thinking`=512。
  - 消息用 `tokenizer_qwen36.apply_chat_template(add_generation_prompt=True, enable_thinking=True/False)` 编码；`enable_thinking=False` 的模板前缀含空 `<think>\n\n</think>\n\n`，生成 token 全为 answer；`enable_thinking=True` 模板以 `<think>\n` 结尾，生成 token 按 `</think>`（token id 248069）切分为 thinking 段与 answer 段。
  - 输出顺序/随机性：每条独立固定 seed=0，不重试（只记录 n_tokens、是否触顶、是否含 `</think>`）。
  - 修订说明（2026-12-20 21:59，smoke 4 条验证后、正式数据采集前）：Qwen3.6 在 thinking 模式下思考较长，512 token 内常未出现 `</think>`；预注册约定：`thinking` 提取段 = 生成 token 中 `</think>` 之前的部分；若触顶仍无 `</think>`，则提取段 = 全部生成 token（thinking 前缀），登记 `think_end_missing=true`，不把该条判无效、也不追加生成；`off` 提取段 = 去除空 think 前缀后的生成 answer token。此修订不改变样本量、词、源、CoT 定义与判据。
- 预期 GEN 总量：3 词 × 2 对比源 × 8 对 × 2 版本 × 2 CoT 模式 = **192 次 GEN**（不扩样）。

## 三、同模型同精度前置（§7.5 硬前置）

- **主提取精度：Q4 GGUF 本身**。用 `strata-q36 --probe-file <tsv> --dump-residuals-dir <dir> --fixed-experts`（GPU1，`--max-context 2048`）对上述 192 条完整 token 序列（chat 模板 prompt + 已生成 token）做一次前向，导出逐层残差 `[layer][token][dim]` f32；取 engine layer 19（与 HF hidden_states[20] 对齐，T4e 实测方向余弦 0.9986）。
  - 说明：probe 是 prompt 相位前向；由于因果注意力，输出段第 t 个 token 位置处的残差与 decode 该 token 时的层残差等价（同一权重/同一 KV 精度），用于同精度方向构造。
- **交叉核对：BF16 参考**。同一批完整 token 序列送入本地 `native-bf16` HF 模型（`data/models/motivation_v2/native-bf16`，与既有 T3/T4 提取同路径）取 HF `hidden_states[20]`，按完全相同的 token 选择与方向公式计算 BF16 参比方向。
- **前置判据（仅精度/对齐检查，不是行为阈值）**：12 个（3 词 × 4 cell）方向上，`cos(Q4方向, BF16方向)` 在 engine layer 19 / HF hidden_states[20] 处 **均值 ≥ 0.95 且最小值 ≥ 0.90** 视为同精度对齐通过：
  - 通过 → 行为验收表使用 Q4 同精度方向（BF16 方向仅作核对/记录）。
  - 不通过 → 不进入行为验收，先报告为精度/层对齐问题并等待人类裁决（不改判据、不换层硬跑）。

## 四、方向构造（对每个 cell × 词）

1. token 选择：
   - 对每条序列，按 chat 模板切出「提取段」：`off` = 生成的 answer token 段；`thinking` = 生成 token 中 `<think>` 之后、`</think>` 之前的 token 段（不含边界 token 248068/248069 与特殊 token）；若触顶无 `</think>` 则取全部生成 token（见 §二修订说明，登记 `think_end_missing`）。
   - 内容 token 掩码：沿用 `extract_token_level.content_mask` 规则（剔除 Unicode 类别 P/Z/S/N、中文高频虚词、纯粒子/数词 token），并补充英文高频虚词表（the/a/an/and/or/of/to/in/on/at/is/are/was/were/be/been/it/this/that/with/for/as/by/from/but/not/no/so/if/then/than/there/their/they/you/your/i/we/he/she/his/her/its/our/them/me/my/do/does/did/have/has/had/will/would/can/could/should/may/might/about/into/over/after/before/while/what/when/where/which/who/how/all/any/some/more/most/very/just/also/only/even/still/too/up/down/out/off/again/further/once/here/then/once）。
2. 对每条序列在提取段内对选中 token 的残差取算术均值 → 序列向量 `x`。
3. 对每一对 `p`：`d_p = x_target,p − x_control,p`；方向 `v = normalize(mean_p d_p)`（对比差值均值，不做跨词中心化，与 option4 对比源口径一致）。
4. 配对有效性：一条序列在提取段内选中 token 数 < 10 视为无效；一对中任一版本无效则该对剔除；有效对 < 6 的 cell×词不构造方向、不进入行为测试（如实登记为 insufficient）。
5. 记录诊断量（不改判据）：有效对数、每对 `cos(d_p, v)` 均值/最小、`||mean d_p||`、段平均 token 数、方向两两余弦（12 个方向间）、与既有 T5/option4 方向余弦（仅诊断）。

## 五、行为验收（复用既有协议，不改阈值/评审口径）

- 协议：`ba-3axis-v1`（与 pilot3 / pilot4 / 全量一致）
  - Q1-B prompt：30 条 `data/reports/motivation_v2/behavior_prompts_v1.json`（生活/职场/社交各 10，去泄漏）。
  - Baseline：复用 pilot3 baseline 90 条（`behavior_ab_raw_pilot3.json` 的 `records.baseline`；noise_floor_max=0.0）。
  - 注入：12 个条件（3 词 × 4 cell），每条件 30 prompt × R_inj=1；c=0.3，单 unit，engine layer 19，按 `t7_inject.build_unit` 同公式（layer19 标定 `calib.json`：h_norm=3.1592 / sigma=0.3854687 / p_bar=-0.0034575 / QSA），`alpha_abs=c*h_norm=0.94776`，clamp=`p_bar±3σ`，`flags=2`，`g=1.0`。
  - 生成：greedy temperature=0 seed=0 max_new=64（与 pilot3/pilot4 完全相同）；生成后下发 `STEER enabled=false` 确认 `STEER_OK units=0`。
  - 裁判（Q4-A）：同引擎归零盲评，rubric_version=`ba-3axis-v1`（action/warmth/decision 0–10），`P3.JUDGE_TEMPLATE`、严格 JSON 解析、失败重试 1 次、shuffle seed=20261220；裁判阶段不得出现 `steer_audit`。
- 总量：12 × 30 = 360 注入 GEN + 360 裁判 GEN = **720 GEN**（不扩样）。
- 硬约束（全部满足才算有效）：`identity_ok` 全 True；`inject_failures` 总 0；`audit_missing`=0；裁判阶段 `steer_audit` 违规 0；归零 `units=0`；judge 解析失败率 < 5%；缺失 prompt 率 ≤ 5%。
- 主判据（**不改动**）：每条件每轴按 `P3.compute_condition_stats`（n_prompts=30, r_base=3, r_inj=1, noise_floor_max=0.0）：
  - `|mean_delta| ≥ 1.0` ∧ 同向 `≥ 20/30` ∧ `|mean_delta| > 0.5` ∧ 缺失 ≤5% ∧ 至少 1 轴命中 → `condition_passed=true`。
  - 本轮 `pass = (任一条件 condition_passed=true) ∧ 硬约束全过`。
  - 「接近 3.6 水平」以既有 Q2-A 阈值（1.0 / 20-of-30，原协议即按 3.6 成功案例设定的强效应门槛）为量化参照；连续报告 best |Δ|、same-sign、按轴分布，不做任何事后阈值改写。
- 方向表：新建 `data/generated/emotion171/option4/steer_vectors_loadable_cot_source_2x2.json`（模板复制既有 loadable 表，登记 12 个诊断专用 slot：`angry`=slot 75 对应的 4 个 cell 用 230–233、`jealous`=234–237、`happy`=238–241；仅 engine layer 19 非零，其余层 0），`status=draft_diag_p2`、`test_only=true`，不写 catalog/registration/calibration，不碰既有 slot 与 106 方向。

## 六、判定与分支（预注册，不事后改写）

1. **前置不通过**（Q4↔BF16 方向余弦未达第三节）：停止行为阶段，报告精度/对齐原因。
2. **任一条件达到 Q2-A 且硬约束全过**：报告该 cell×词命中（接近/达到 3.6 水平）。106 方向仍保持 `draft`、T5/T7/T9 仍 blocked；**不直接 promote、不直接扩全量**，按人类规则另行预注册「未见词/新 prompt 确认实验 + 人工审查」后再谈。
3. **全部未达 Q2-A**：
   - 若 best |Δ| 仍落在 0.5–0.7 且 same-sign 无实质改善 → 按人类裁决分支，才回到机制结论（转增益调制型 buff 等产品退路，需人类另行决策；本预注册不自动启动任何产品转向）。
   - 若 best |Δ| 明显高于 0.7 但未达 1.0 或同向未达 20/30 → 如实报告为部分改善（中间档），不移动阈值，交由人类裁决是否做新 prereg。
4. 不重试已穷尽杠杆（不再做换层扫描、多方向组合、c=0.5 饱和、prompt-centered 去偏置、106 全量、边界词复测）；不改造 Q2-A 阈值/评审口径；不修改 `public/`、catalog/registration/calibration；不推送任何仓库。

## 七、产物与可复现

- 语料/提示：`build/motivation_v2/emotion171/option4/cot_source_2x2_prompts.json`（由 `make_cot_source_2x2_prompts.py` 生成，含 48 对 prompt）。
- 生成记录：`data/generated/emotion171/option4/cot_source_2x2/generated.json`（192 条：prompt_ids/gen_ids/segments/n_tokens/text）。
- 残差与前置：`data/generated/emotion171/option4/q4_dump_2x2/`（probe dumps）；`data/generated/emotion171/option4/cot_source_2x2_q4.npz`、`cot_source_2x2_bf16.npz`、`cot_source_2x2_directions.npz`；报告 `data/reports/motivation_v2/etests/cot_source_2x2_prereq.{json,md}`。
- 方向表：`data/generated/emotion171/option4/steer_vectors_loadable_cot_source_2x2.json`。
- 行为验收：`data/reports/motivation_v2/etests/cot_source_2x2_behavior.{json,md}`、`cot_source_2x2_behavior_raw.json`、`cot_source_2x2_behavior.log`；脚本 `build/motivation_v2/emotion171/option4/cot_source_2x2_behavior.py`。
- 辅助脚本：`make_cot_source_2x2_prompts.py`、`generate_cot_source_2x2.py`、`extract_cot_source_2x2.py`（同一目录）。
