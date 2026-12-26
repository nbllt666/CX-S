# Tasks：ASK-20261220-02 裁决补充与 2×2 构向口径诊断

- 顶部状态：进行中（T1–T5 已完成；T6–T9 未开始/当前不可判定）
- 依赖：T1→T2→T3→T4→T5→T6→T7→T8→T9；T6 需 GPU1 空闲且无长任务冲突；T7 依赖 T6；T8 依赖 T7 gate 通过。

| Task | 内容 | 依赖 | 闭合判据（预定义） | 状态 | 证据 |
|---|---|---|---|---|---|
| T1 | 记录人类裁决补充（处置不变/五杠杆停止/收回机制天花板/唯一批准 2×2/产品退路暂缓）并更新锚点 | — | 新变更文档 + current-note 章节 + ASK 追踪行含裁决要点 | completed | `.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`、`current-note.md`、`.trae/documents/20261220_模块0_上一轮授权收尾.md` |
| T2 | 中止 P1 换杠杆诊断并登记 | T1 | `lever_diag_p1_raw.json` status=aborted_superseded_by_human_ruling_20261220；4 条件记录保留；无 `lever_diag_p1.json/.md` 统计报告；pre-registration 追加中止记录 | completed | `data/reports/motivation_v2/etests/lever_diag_p1_raw.json`、`diag_preregistration_levers.md` 中止记录节 |
| T3 | 写定 2×2 预注册（数据采集前） | T1 | `diag_preregistration_cot_source_2x2.md` 存在，含 3 词/2 源/2 CoT/8 对、token 掩码、方向公式、Q4↔BF16 gate（0.95/0.90）、行为协议与 Q2-A 不变、分支与约束、thinking 触顶修订 | completed | `data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md` |
| T4 | 生成提示语与 3×2×8×2×2=192 条 Q4 语料 | T3 | `cot_source_2x2_prompts.json` 96 行/48 对、real_decision 泄漏 0；`generated.json` 192 条 status=complete；记录 token ids/切分/`think_end_missing`/`hit_max_new` | completed | `build/motivation_v2/emotion171/option4/{make_cot_source_2x2_prompts.py,cot_source_2x2_prompts.json,generate_cot_source_2x2.py}`、`data/generated/emotion171/option4/cot_source_2x2/{generated.json,probes.tsv}`、`cot_source_2x2_generate.log`（192/192，2120.1 s） |
| T5 | token 选择与段统计 | T4 | `selection.json` 192 items、192 valid（≥10 token/序列）；各 cell 选中均值可查；thinking `think_end_missing` 登记 | completed | `extract_cot_source_2x2.py select`、`cot_source_2x2/selection.json`、`cot_source_2x2_select.log` |
| T6 | Q4 probe dump 全量 192 条（WSL GPU1，`--prefill 1024`） | T5 | 实际 192 ok / 0 failed，692.9 s，27 GB（2026-12-26）；tokens/ids 逐条校验通过 | completed | `data/generated/emotion171/option4/q4_dump_2x2/`、`etests/cot_source_2x2_q4_dump.log` |
| T7 | Q4 向量、BF16 同序列交叉核对、12 方向与 gate | T6 | 实际：`cot_source_2x2_q4.npz`（192×40×2048）、`cot_source_2x2_bf16.npz`（192×5×2048）；prereq gate **passed**（mean 0.99893 / min 0.99774）；BF16 加载需 `USE_HUB_KERNELS=NO`（修复后 1080.4 s） | completed | `build/motivation_v2/emotion171/option4/extract_cot_source_2x2.py {q4,bf16,analyze}` |
| T8 | 生成方向表 + 12 条件行为验收 | T7（gate 通过） | 实际：表 sha `ae1d31662cb83e70`（slots 230–241）；12 条件行为 360 注入+360 裁判 1739.7 s；`pass=false`、0/12、硬约束全过（identity 360/360、failures=0、parse 4/360=1.11%）；best happy_rp_off decision −0.6333（7/30） | completed | `extract_cot_source_2x2.py table`、`cot_source_2x2_behavior.py` |
| T9 | 最终判定、分支处置与锚点回填 | T8 | 实际：gate 通过、全部未达（0/12）→ 按分支 3 报告，不扩全量/不 promote；2026-12-26 已更新 current-note/新文档/ASK/final report/acceptance/manifest（旧 spec 待终审） | completed | 待产 |

## 依赖关系（Mermaid）

```mermaid
graph LR
T1-->T2-->T3-->T4-->T5-->T6-->T7-->T8-->T9
```

## 人类收工指令（2026-12-20）

- 人类 2026-12-20 收工指令：**下次 ABCD 一起改，火力覆盖（保证速度与成功率）；今天收工。** A=构向口径（对比源/RP vs 真实决策、CoT/提取段、聚合与层）、B=测量与验收口径（行为任务、rubric/指标、样本与统计功效）、C=注入递送/机制（层/位置、decode/prefill、alpha/clamp/gain 调制）、D=其他工程口径细节（chat 模板/语言/精度链路）；下次行动按四项合并覆盖并在预注册中显式冻结变更与判据；仍不跳过证据链，不自动 promote/扩全量。
- 本次收工边界：T6–T9 维持未开始/当前不可判定；不启动 Q4 dump 或行为验收。

- MTP/vLLM 补充（2026-12-26）：新版 vLLM 默认启用 MTP；已核查历史 vLLM 日志（0.34.0）均为 speculative_config=None，行为实验用 strata-q36 --mtp 0，故历史结论不受 MTP 影响；下次任何 vLLM 提取/评测/注入须显式核对/禁用 speculative/MTP（记录 speculative_config；若生产开 MTP 需验证注入覆盖 draft/verify 或主模型输出一致）。
