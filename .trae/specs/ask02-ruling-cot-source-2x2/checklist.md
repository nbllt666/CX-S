# Checklist：ASK-20261220-02 裁决补充与 2×2 构向口径诊断

- 对应 spec：`spec.md`；tasks：`tasks.md`
- 状态图例：`[x]` 已闭合（有实体证据）；`[ ]` 未闭合/未开始（当前不可判定）
- 顶部状态：**10 / 10 验收项已闭合（2026-12-26）**：gate 通过、行为 pass=false 0/12（未达标）；不宣称行为达标、不 promote。

## A. 裁决落盘与边界

- [x] AC-1 预注册存在且早于正式语料生成，含冻结条件/前置 gate/判据/分支/约束。证据：`data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md`（含 thinking 触顶修订）。
- [x] AC-5 P1 中止登记：`lever_diag_p1_raw.json` `status=aborted_superseded_by_human_ruling_20261220`，4 条件（120 条）保留，未生成统计报告，不用于结论。证据：raw + `diag_preregistration_levers.md` 中止记录。
- [x] AC-9a 106 方向保持 `draft` / `injectable_directions=0`；T5/T7/T9 继续 blocked；未改 Q2-A 阈值；未 promote；未推送。证据：本轮仅新增脚本/预注册/语料/报告，未改 catalog/registration/calibration。
- [x] AC-9b `check_public_contracts.py` PASS（27 文件）。证据：2026-12-20 22:37 运行输出。

## B. 语料与选择

- [x] AC-2 提示语：96 行 / 48 对；real_decision 用户文本情绪词泄漏 0。证据：`cot_source_2x2_prompts.json`、`make_cot_source_2x2_prompts.py` 输出。
- [x] AC-3 生成：192/192 条，status=complete，2120.1 s；thinking 96/96 触顶 512 且 `think_end_missing` 登记、off 96/96 未触顶。证据：`data/generated/emotion171/option4/cot_source_2x2/generated.json`、`probes.tsv`、`cot_source_2x2_generate.log`。
- [x] AC-4 选择：192/192 valid（≥10 token/序列）；各 cell 选中均值（rp_off 84.0–89.9、decision_off 73.7–80.5、thinking 238.9–271.8）。证据：`selection.json`、`cot_source_2x2_select.log`。

## C. 残差、前置与行为（2026-12-26 已闭合，结果未达标）

- [x] AC-6 全量 Q4 probe dump：实际 192 ok / 0 failed、692.9 s、27 GB；tokens/ids 逐条校验通过（2026-12-26）。证据：`data/generated/emotion171/option4/q4_dump_2x2/`、`etests/cot_source_2x2_q4_dump.log`。
- [x] AC-7 同模型同精度前置：`cot_source_2x2_{q4,bf16}.npz` + `cot_source_2x2_prereq.{json,md}`；12 方向 Q4↔BF16 余弦 mean **0.99893** / min **0.99774**，gate **passed**。
- [x] AC-8 方向表与行为验收：表 sha `ae1d31662cb83e70`（slots 230–241、`draft_diag_p2`、`test_only=true`）；12 条件行为验收 360 注入+360 裁判、1739.7 s、`pass=false`、0/12、硬约束全过（identity 360/360、failures=0、zero OK、parse 4/360=1.11%）；best happy_rp_off decision −0.6333（7/30）。**未达 Q2-A，不 promote/不扩全量**。
- [x] AC-10 最终交接：gate 通过、全部未达（0/12）→ 按分支 3 报告；2026-12-26 已更新 current-note/新文档/ASK/final report/acceptance/manifest；未改阈值/未 promote；契约 PASS（27 文件）。

## D. 锚点与交接核查

- [x] `current-note.md` 新增「2026-12-20 22:40 追加：ASK-20261220-02 裁决补充与 2×2 诊断（进行中）」节，含做到哪了/为什么/未闭合项/接续入口。
- [x] `.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md` 含五章 + 三段交接；`20261220_模块0_上一轮授权收尾.md` ASK 追踪行已更新；`ASK-20261220-02_final_report.md` 第十一节已追加；acceptance md/json、tasks/checklist、artifacts_manifest 已更新。
- [x] 无遗留后台进程 / GPU 空闲（收工前核查）。

## E. 未闭合项（诚实边界）

1. AC-6/7/8/10 未闭合：Q4 dump、BF16 交叉核对、方向余弦 gate、方向表、行为验收与最终判定均未开始，状态为「当前不可判定」，不得写成完成或达标。
2. thinking 96/96 触顶（512）且无 `</think>`：按预注册修订使用 thinking 前缀并登记；不等同完整 thinking 段。
3. `ASK-20261220-01` 仍为 LLM 代理已填 / human `pending`（非人工复核）。
4. 产品退路（乘性调制/缩强方向/会话级弱先验）按裁决暂缓，待 2×2 结果后另议。

## F. GN-004 独立审查记录

- 审查 agent id：`a25152b1-aed1-4140-bae5-1e1aff7bdc88`；结论：**警示放行**（无阻断、无 SOFT_BLOCK；实体/数值/越权核查通过）。
- 观察项处置：W1 spec 三值词/状态口径已修（「已闭合」）；W2 台账已按 Task 编号逐行展开并补 T9 行；W3 AC-9 口径已统一（spec 与 checklist 均写契约 PASS 27 文件）；W4 冒烟 dump 无实体残留（临时目录已清理，结果记录在变更文档 §3.5 与文档头部说明）。
- 未独立验证限界：预注册修订前原文件 mtime 依赖文件系统；冒烟 dump 仅执行者记录（临时目录已清）。

## G. 人类收工指令（2026-12-20）

- 人类 2026-12-20 收工指令：**下次 ABCD 一起改，火力覆盖（保证速度与成功率）；今天收工。** A=构向口径（对比源/RP vs 真实决策、CoT/提取段、聚合与层）、B=测量与验收口径（行为任务、rubric/指标、样本与统计功效）、C=注入递送/机制（层/位置、decode/prefill、alpha/clamp/gain 调制）、D=其他工程口径细节（chat 模板/语言/精度链路）；下次行动按四项合并覆盖并在预注册中显式冻结变更与判据；仍不跳过证据链，不自动 promote/扩全量。
- 本次收工：AC-6/7/8/10 保持未闭合；无遗留后台进程。

- MTP/vLLM 补充（2026-12-26）：新版 vLLM 默认启用 MTP；已核查历史 vLLM 日志（0.34.0）均为 speculative_config=None，行为实验用 strata-q36 --mtp 0，故历史结论不受 MTP 影响；下次任何 vLLM 提取/评测/注入须显式核对/禁用 speculative/MTP（记录 speculative_config；若生产开 MTP 需验证注入覆盖 draft/verify 或主模型输出一致）。
