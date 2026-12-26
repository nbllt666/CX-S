# Spec：ASK-20261220-02 裁决补充（归因修正）与 2×2 构向口径诊断

- 状态：**已闭环（2026-12-26）**：前置 gate 通过；行为 pass=false、0/12 未达 Q2-A；不 promote/不扩全量；详见 `20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`
- 时间：2026-12-20
- 人类依据：2026-12-20「ASK-20261220-02 裁决补充：归因修正与下一步」
- 关联 pre-registration：`data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md`
- 关联变更记录：`.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`

## 一、背景与范围

上一轮 E1/E2/E3、方案 4、全量 106 词与 top30 饱和档全部未达 Q2-A（best |mean_delta| 0.40–0.7241，同向 ≤10/30），硬约束全过（链路 AC 已过、行为效应量未达标、效应不可复现 r≈0.036）。人类裁决补充：

1. **处置不变**：106 方向保持 `draft` / `injectable_directions=0`，T5/T7/T9 继续 blocked；不改 Q2-A 阈值、不 promote；标注补独立理由。
2. **停止五条已穷尽杠杆**（c 到 clamp 饱和、prompt-centered 去偏置、方案 4 多层/双源融合、106 词全量、边界词饱和档），不再扩样/复测。
3. **收回「机制天花板」定性**：改归因为「构向口径 × 测量口径错配」；读数不收回、换解释。
4. **唯一批准的下一步**：3 词（angry / jealous / happy）规模 **2×2 诊断**（对比源 RP 故事 / 真实决策情境 × CoT off / thinking 段提取），前置为同模型同精度重提一小批并验方向余弦；判据看行为 Δ 能否接近 3.6 水平（Q2-A 阈值不变 1.0 / 20-of-30）。
5. **约束**：不扩样、不动阈值、不换评审口径、不重试已穷尽杠杆；产品退路（乘性调制/缩强方向/会话级弱先验）暂缓裁决。

**Non-goals**：不修改 `public/`、catalog/registration/calibration；不 promote 任何方向；不启动全量/产品转向；不改 Q2-A 阈值或 rubric；不重试 P1 换层/多方向组合。

## 二、需求（Requirements）

- **REQ-1 裁决落盘**：记录处置不变、五杠杆停止、归因修正措辞与 3.6 对照三要点；更新 ASK 追踪与锚点。
- **REQ-2 P1 中止登记**：中止换杠杆诊断并保留 raw；不生成统计报告、不用于结论。
- **REQ-3 2×2 预注册**：数据采集前写定预注册：3 词、2 对比源、2 CoT 模式、8 对/源、token 选择/方向公式、Q4↔BF16 方向余弦前置 gate（均值≥0.95、最小≥0.90）、行为协议与判据不变、分支。
- **REQ-4 同模型同精度语料**：使用服务同款 Q4 GGUF（`strata-q36 --serve`，GPU1，greedy）生成 3×2×8×2×2=192 条；保留 token 序列供 probe dump。
- **REQ-5 残差与前置**：Q4 GGUF `--probe-file/--dump-residuals-dir`（`--prefill 1024`）提取 engine layer 19；BF16 同序列 HF hidden_states[20] 参比；计算 12 个方向的 Q4↔BF16 余弦并按 gate 判定；未通过不得进入行为阶段。
- **REQ-6 行为验收**：Q2-A 不变（`ba-3axis-v1`、30 prompt、baseline pilot3 90、12 条件×R_inj=1、c=0.3、layer19 单 unit、同引擎归零盲评、严格解析重试 1 次）；360 注入 + 360 裁判 = 720 GEN；硬约束全过才有效。
- **REQ-7 诚实与边界**：未完成项以「当前不可判定」记录，不写成完成；不 promote、不扩全量；证据链可追溯（JSON/MD/log/raw）。

## 三、验收标准（Acceptance Criteria）

- **AC-1**：预注册 `diag_preregistration_cot_source_2x2.md` 存在且早于正式语料生成；含冻结条件、前置 gate、判据、分支、约束。
- **AC-2**：`cot_source_2x2_prompts.json` 96 行/48 对；real_decision 用户文本情绪词泄漏 0。
- **AC-3**：`generated.json` 192 记录、status=complete；记录 token ids/切分/`think_end_missing`/`hit_max_new`；实测 2120.1 s；thinking 96/96 触顶且 `think_end_missing` 登记（按预注册修订）。
- **AC-4**：`selection.json` 192/192 valid（≥10 token/序列）；各 cell 选择均值可查。
- **AC-5**：P1 raw 标 `aborted_superseded_by_human_ruling_20261220`，4 条件记录保留，无统计报告。
- **AC-6**：probe dump 全量 192 条成功（0 failed）、dump tokens 与完整序列一致；`--prefill 1024` 覆盖最大长度 699（冒烟已验证，全量待跑）。
- **AC-7**：Q4↔BF16 方向余弦 gate 有结果并判定 `passed`；gate 未通过时行为表不生成。
- **AC-8**：仅 gate 通过后生成 `steer_vectors_loadable_cot_source_2x2.json`（slots 230–241，`status=draft_diag_p2`、`test_only=true`）并执行 12 条件行为验收；输出 `cot_source_2x2_behavior.{json,md,raw}`；硬约束全过；`pass` 判定不改阈值。
- **AC-9**：全程 106 保持 `draft`、T5/T7/T9 blocked、未改阈值未 promote；`check_public_contracts.py` PASS（27 文件）。
- **AC-10**：锚点（`current-note.md`、`.trae/documents/`、ASK 追踪、final report、acceptance、tasks/checklist）与产物一致，含三段交接。

## 四、当前状态（三段交接）

### (1) 工程过程

人类裁决补充 → P1 中止并标记 raw → 写定 2×2 预注册（含 thinking 触顶修订）→ 生成提示语 96 行 → Q4 引擎生成 192/192（2120.1 s）→ select 192/192 valid → 最长序列 699 token 单条 probe dump 冒烟 rc=0（72.7 s，含加载）→ 收工前回填锚点并补本 spec。

### (2) 交接状态

- 已闭合：AC-1、AC-2、AC-3、AC-4、AC-5、AC-9（契约 PASS 27 文件）；AC-6 仅冒烟验证、全量未跑（当前不可判定）。
- **当前不可判定**：AC-6 全量 dump、AC-7 方向余弦 gate、AC-8 方向表与行为验收、AC-10 最终交接（待结果）。
- **未开始**：`extract_cot_source_2x2.py dump/q4/bf16/analyze/table`、`cot_source_2x2_behavior.py`。
- 未开始：`extract_cot_source_2x2.py dump/q4/bf16/analyze/table`、`cot_source_2x2_behavior.py`。

### (3) 最终结果（已完成部分）

- 实体产物：`cot_source_2x2_prompts.json`（93,124 B）、`cot_source_2x2/generated.json`（2,835,491 B，192 条）、`probes.tsv`（464,670 B，192 条）、`selection.json`（631,718 B，192 valid）、`cot_source_2x2_generate.log`、`cot_source_2x2_select.log`、本 spec 三件套。
- 验证结论：192/192 生成与选择有效；thinking 96/96 触顶按预注册修订登记；real_decision 泄漏 0；Q4↔BF16 gate 与行为结果尚未产生（不得宣称达标）。

## 五、Subagent 执行台账

| 阶段标签 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| GN-004-spec 审查 | — | GN-004 | 独立审查结论（警示放行，W1–W4） | a25152b1-aed1-4140-bae5-1e1aff7bdc88 | `.trae/specs/ask02-ruling-cot-source-2x2/checklist.md` | 回退本 spec 三件套修订 | 已完成（警示放行，无阻断/无 SOFT_BLOCK；W1–W3 已修、W4 已登记） |
| T1 | — | 主线程（非subagent） | 裁决补充落盘与锚点 | 主线程（非subagent） | `current-note.md`、`.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md` | 修订文档 | 已完成 |
| T2 | — | 主线程（非subagent） | P1 中止登记 | 主线程（非subagent） | `data/reports/motivation_v2/etests/lever_diag_p1_raw.json`、`diag_preregistration_levers.md` | 保留 raw 重标 | 已完成 |
| T3 | — | 主线程（非subagent） | 2×2 预注册 | 主线程（非subagent） | `data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md` | 按修订说明重写 | 已完成 |
| T4 | — | 主线程（非subagent） | 提示语 + 192 条语料生成 | 主线程（非subagent） | `data/generated/emotion171/option4/cot_source_2x2/generated.json`、`probes.tsv`、`etests/cot_source_2x2_generate.log` | 保留已完成记录、重跑剩余 | 已完成 |
| T5 | — | 主线程（非subagent） | token 选择 192/192 valid | 主线程（非subagent） | `data/generated/emotion171/option4/cot_source_2x2/selection.json`、`etests/cot_source_2x2_select.log` | 重跑 select | 已完成 |
| T6 | — | 主线程（非subagent） | 全量 Q4 probe dump | 主线程（非subagent） | `data/generated/emotion171/option4/q4_dump_2x2/`、`etests/cot_source_2x2_q4_dump.log` | 清理半成品目录重跑 | 待启动（单条冒烟已完成） |
| T7 | — | 主线程（非subagent） | q4/bf16 向量 + 方向余弦 gate | 主线程（非subagent） | `data/generated/emotion171/option4/cot_source_2x2_{q4,bf16}.npz`、`etests/cot_source_2x2_prereq.{json,md}` | 保留 raw 不伪造 gate | 待启动 |
| T8 | — | 主线程（非subagent） | 方向表 + 12 条件行为验收 | 主线程（非subagent） | `data/generated/emotion171/option4/steer_vectors_loadable_cot_source_2x2.json`、`etests/cot_source_2x2_behavior.{json,md,raw}` | 保留 raw 重新验收 | 待启动（依赖 T7 gate 通过） |
| T9 | — | 主线程（非subagent） | 最终分支判定与锚点回填 | 主线程（非subagent） | `current-note.md`、`ASK-20261220-02_final_report.md`、acceptance/manifest | 回退至 T8 产物 | 待启动 |
